"""Minimaler EWS-Server zum Testen: Basic-Anmeldung, ServerVersionInfo, CreateItem (MimeContent) mit Impersonation.

Speichert jede gesendete Mail als .eml in OUT_DIR, inkl. Angaben zu Disposition und impersoniertem Postfach.
"""
import base64
import json
import os
import re
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD = "FIRMA\\svc-ees", "Svc!Pass2026"
OUT_DIR = os.environ.get("OUT_DIR", "/tmp/ews-out")
ALLOWED = {"anna.schmidt@firma.test", "admin@firma.test", "chef@firma.test", "noreply@firma.test"}
os.makedirs(OUT_DIR, exist_ok=True)

HDR = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
       '<s:Header><h:ServerVersionInfo MajorVersion="15" MinorVersion="2" MajorBuildNumber="1544" '
       'MinorBuildNumber="4" Version="V2017_07_11" xmlns:h="http://schemas.microsoft.com/exchange/services/2006/types" '
       'xmlns="http://schemas.microsoft.com/exchange/services/2006/types"/></s:Header><s:Body>')
FTR = '</s:Body></s:Envelope>'
M = 'xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages" ' \
    'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types"'


def ok_create():
    return (HDR + f'<m:CreateItemResponse {M}><m:ResponseMessages><m:CreateItemResponseMessage ResponseClass="Success">'
            '<m:ResponseCode>NoError</m:ResponseCode><m:Items/></m:CreateItemResponseMessage></m:ResponseMessages>'
            '</m:CreateItemResponse>' + FTR)


def err(op, code, text):
    return (HDR + f'<m:{op}Response {M}><m:ResponseMessages><m:{op}ResponseMessage ResponseClass="Error">'
            f'<m:MessageText>{text}</m:MessageText><m:ResponseCode>{code}</m:ResponseCode><m:DescriptiveLinkKey>0'
            f'</m:DescriptiveLinkKey></m:{op}ResponseMessage></m:ResponseMessages></m:{op}Response>' + FTR)


def resolve_empty():
    return (HDR + f'<m:ResolveNamesResponse {M}><m:ResponseMessages><m:ResolveNamesResponseMessage ResponseClass="Error">'
            '<m:MessageText>No results were found.</m:MessageText><m:ResponseCode>ErrorNameResolutionNoResults'
            '</m:ResponseCode><m:DescriptiveLinkKey>0</m:DescriptiveLinkKey></m:ResolveNamesResponseMessage>'
            '</m:ResponseMessages></m:ResolveNamesResponse>' + FTR)


def denied(who):
    if who.startswith("nobox"):
        return 500, HDR + '<s:Fault><faultcode xmlns:a="http://schemas.microsoft.com/exchange/services/2006/types">a:ErrorNonExistentMailbox</faultcode><faultstring xml:lang="en-US">The SMTP address has no mailbox associated with it.</faultstring><detail><e:ResponseCode xmlns:e="http://schemas.microsoft.com/exchange/services/2006/errors">ErrorNonExistentMailbox</e:ResponseCode><e:Message xmlns:e="http://schemas.microsoft.com/exchange/services/2006/errors">The SMTP address has no mailbox associated with it.</e:Message></detail></s:Fault>' + FTR
    return 500, HDR + '<s:Fault><faultcode xmlns:a="http://schemas.microsoft.com/exchange/services/2006/types">a:ErrorImpersonateUserDenied</faultcode><faultstring xml:lang="en-US">The account does not have permission to impersonate the requested user.</faultstring><detail><e:ResponseCode xmlns:e="http://schemas.microsoft.com/exchange/services/2006/errors">ErrorImpersonateUserDenied</e:ResponseCode><e:Message xmlns:e="http://schemas.microsoft.com/exchange/services/2006/errors">The account does not have permission to impersonate the requested user.</e:Message></detail></s:Fault>' + FTR


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _auth_ok(self):
        h = self.headers.get("Authorization", "")
        if not h.startswith("Basic "):
            return False
        u, _, p = base64.b64decode(h[6:]).decode().partition(":")
        return (u in (USER, "svc-ees@firma.test")) and p == PASSWORD

    def _send(self, code, body, ctype="text/xml; charset=utf-8", extra=None):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._auth_ok():
            return self._send(401, "", extra={"WWW-Authenticate": 'Basic realm="mail.firma.test"'})
        self._send(200, "<html>EWS</html>", "text/html")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n).decode("utf-8", "replace")
        if not self._auth_ok():
            return self._send(401, "", extra={"WWW-Authenticate": 'Basic realm="mail.firma.test"'})
        with open(os.path.join(OUT_DIR, "requests.log"), "a") as f:
            f.write(body[:3000] + "\n-----\n")
        if "<m:ConvertId" in body:
            return self._send(200, err("ConvertId", "ErrorInvalidIdMalformed", "Id is malformed."))
        if "<m:GetFolder" in body:
            imp = re.search(r"<t:PrimarySmtpAddress>([^<]+)</t:PrimarySmtpAddress>", body)
            who = imp.group(1).lower() if imp else ""
            if who and who not in ALLOWED:
                return self._send(*denied(who))
            fid = re.search(r'DistinguishedFolderId Id="(\w+)"', body)
            fid = fid.group(1) if fid else "root"
            name = {"root": "Root", "sentitems": "Gesendete Elemente"}.get(fid, fid)
            return self._send(200, HDR + f'<m:GetFolderResponse {M}><m:ResponseMessages><m:GetFolderResponseMessage '
                              'ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode><m:Folders><t:Folder>'
                              f'<t:FolderId Id="ID-{fid}" ChangeKey="CK1"/><t:ParentFolderId Id="ID-root" ChangeKey="CK1"/>'
                              f'<t:FolderClass>IPF.Note</t:FolderClass><t:DisplayName>{name}</t:DisplayName>'
                              '<t:TotalCount>0</t:TotalCount><t:ChildFolderCount>0</t:ChildFolderCount>'
                              '<t:EffectiveRights><t:CreateAssociated>true</t:CreateAssociated><t:CreateContents>true'
                              '</t:CreateContents><t:CreateHierarchy>true</t:CreateHierarchy><t:Delete>true</t:Delete>'
                              '<t:Modify>true</t:Modify><t:Read>true</t:Read><t:ViewPrivateItems>true</t:ViewPrivateItems>'
                              '</t:EffectiveRights><t:UnreadCount>0</t:UnreadCount></t:Folder></m:Folders>'
                              '</m:GetFolderResponseMessage></m:ResponseMessages></m:GetFolderResponse>' + FTR)
        if "ResolveNames" in body:
            return self._send(200, resolve_empty())
        if "CreateItem" in body:
            imp = re.search(r"<t:PrimarySmtpAddress>([^<]+)</t:PrimarySmtpAddress>", body)
            disp = re.search(r'MessageDisposition="(\w+)"', body)
            mime = re.search(r"<t:MimeContent[^>]*>([^<]+)</t:MimeContent>", body)
            who = imp.group(1).lower() if imp else ""
            if who and who not in ALLOWED:
                return self._send(*denied(who))
            if False:
                return self._send(500, HDR + '<s:Fault><faultcode xmlns:a="http://schemas.microsoft.com/exchange/services/2006/types">a:ErrorImpersonateUserDenied</faultcode><faultstring xml:lang="en-US">The account does not have permission to impersonate the requested user.</faultstring><detail><e:ResponseCode xmlns:e="http://schemas.microsoft.com/exchange/services/2006/errors">ErrorImpersonateUserDenied</e:ResponseCode><e:Message xmlns:e="http://schemas.microsoft.com/exchange/services/2006/errors">The account does not have permission to impersonate the requested user.</e:Message></detail></s:Fault>' + FTR)
            raw = base64.b64decode(mime.group(1)) if mime else b""
            k = len([f for f in os.listdir(OUT_DIR) if f.endswith(".eml")])
            path = os.path.join(OUT_DIR, f"{k:03d}.eml")
            open(path, "wb").write(raw)
            json.dump({"impersonated": who, "disposition": disp.group(1) if disp else "",
                       "saved_folder": "sentitems" in body}, open(path + ".json", "w"))
            return self._send(200, ok_create())
        return self._send(200, err("Unknown", "ErrorInvalidRequest", "not implemented in mock"))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8443
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(os.path.join(os.path.dirname(__file__), "srv.pem"), os.path.join(os.path.dirname(__file__), "srv.key"))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    srv.serve_forever()
