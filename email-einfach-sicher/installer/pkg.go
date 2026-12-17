package main

// Programmpaket: im Installationsprogramm eingebaut (payload/paket.tar.gz)
// oder vom Benutzer gewählt (neuere Version als .zip oder .tar.gz).

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"compress/gzip"
	"embed"
	"errors"
	"fmt"
	"io"
	"path"
	"strings"
	"time"
)

//go:embed payload/paket.tar.gz
var payloadFS embed.FS

type Package struct {
	Version string
	Data    []byte // tar.gz mit Ordner email-einfach-sicher/
	Source  string
}

func bundledPackage() (*Package, error) {
	b, err := payloadFS.ReadFile("payload/paket.tar.gz")
	if err != nil {
		return nil, err
	}
	v, err := tarVersion(b)
	if err != nil {
		return nil, err
	}
	return &Package{Version: v, Data: b, Source: "eingebaut"}, nil
}

func tarVersion(b []byte) (string, error) {
	gz, err := gzip.NewReader(bytes.NewReader(b))
	if err != nil {
		return "", err
	}
	tr := tar.NewReader(gz)
	found := map[string]bool{}
	version := ""
	for {
		h, err := tr.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return "", err
		}
		name := strings.TrimPrefix(h.Name, "./")
		found[name] = true
		if name == "email-einfach-sicher/VERSION" {
			vb, _ := io.ReadAll(io.LimitReader(tr, 64))
			version = strings.TrimSpace(string(vb))
		}
	}
	for _, need := range []string{"email-einfach-sicher/install.sh", "email-einfach-sicher/update.sh", "email-einfach-sicher/docker-compose.yml", "email-einfach-sicher/manage.sh"} {
		if !found[need] {
			return "", fmt.Errorf("Das Paket ist unvollständig (%s fehlt).", path.Base(need))
		}
	}
	if version == "" {
		return "", errors.New("Das Paket enthält keine Versionsangabe.")
	}
	return version, nil
}

// readPackage akzeptiert die Download-Datei email-einfach-sicher.zip oder ein tar.gz
// und wandelt sie in ein tar.gz mit dem Ordner email-einfach-sicher/ um.
func readPackage(name string, b []byte) (*Package, error) {
	if len(b) > 4 && b[0] == 0x1f && b[1] == 0x8b {
		// tar.gz: Ordnerstruktur prüfen
		if v, err := tarVersion(b); err == nil {
			return &Package{Version: v, Data: b, Source: name}, nil
		}
		return nil, errors.New("Diese Datei ist kein Programmpaket von email. einfach. sicher.")
	}
	zr, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		return nil, errors.New("Bitte die ZIP-Datei von email. einfach. sicher. auswählen.")
	}
	// Präfix ermitteln: Ordner, in dem docker-compose.yml und install.sh liegen
	prefix := ""
	ok := false
	for _, f := range zr.File {
		if path.Base(f.Name) == "install.sh" {
			dir := path.Dir(f.Name)
			for _, g := range zr.File {
				if g.Name == path.Join(dir, "docker-compose.yml") || (dir == "." && g.Name == "docker-compose.yml") {
					ok = true
				}
			}
			if ok {
				if dir == "." {
					prefix = ""
				} else {
					prefix = dir + "/"
				}
				break
			}
		}
	}
	if !ok {
		return nil, errors.New("Diese ZIP-Datei enthält kein Programmpaket von email. einfach. sicher.")
	}
	var out bytes.Buffer
	gz := gzip.NewWriter(&out)
	tw := tar.NewWriter(gz)
	for _, f := range zr.File {
		if !strings.HasPrefix(f.Name, prefix) || strings.Contains(f.Name, "..") {
			continue
		}
		rel := strings.TrimPrefix(f.Name, prefix)
		if rel == "" || strings.HasPrefix(rel, "installer/") || strings.Contains(rel, "__pycache__") {
			continue
		}
		mode := int64(0o644)
		if f.FileInfo().IsDir() {
			_ = tw.WriteHeader(&tar.Header{Name: "email-einfach-sicher/" + strings.TrimSuffix(rel, "/") + "/", Typeflag: tar.TypeDir, Mode: 0o755, ModTime: time.Now()})
			continue
		}
		if strings.HasSuffix(rel, ".sh") {
			mode = 0o755
		}
		rc, err := f.Open()
		if err != nil {
			return nil, err
		}
		data, err := io.ReadAll(rc)
		rc.Close()
		if err != nil {
			return nil, err
		}
		if err := tw.WriteHeader(&tar.Header{Name: "email-einfach-sicher/" + rel, Mode: mode, Size: int64(len(data)), ModTime: f.Modified, Typeflag: tar.TypeReg}); err != nil {
			return nil, err
		}
		if _, err := tw.Write(data); err != nil {
			return nil, err
		}
	}
	_ = tw.Close()
	_ = gz.Close()
	v, err := tarVersion(out.Bytes())
	if err != nil {
		return nil, err
	}
	return &Package{Version: v, Data: out.Bytes(), Source: name}, nil
}

// compareVersions: -1, 0, 1
func compareVersions(a, b string) int {
	pa, pb := strings.Split(a, "."), strings.Split(b, ".")
	for i := 0; i < len(pa) || i < len(pb); i++ {
		var x, y int
		if i < len(pa) {
			fmt.Sscanf(pa[i], "%d", &x)
		}
		if i < len(pb) {
			fmt.Sscanf(pb[i], "%d", &y)
		}
		if x != y {
			if x < y {
				return -1
			}
			return 1
		}
	}
	return 0
}
