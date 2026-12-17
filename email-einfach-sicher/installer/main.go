package main

// Installationsprogramm für email. einfach. sicher.: startet eine lokale Weboberfläche (nur auf diesem Rechner erreichbar)
// und richtet die Anwendung per SSH auf einem Ubuntu-Server ein, aktualisiert, sichert und
// erweitert es.

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/rand"
	"crypto/subtle"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

//go:embed web
var webFS embed.FS

var (
	token     string
	listenURL string

	mu       sync.Mutex
	remote   *Remote
	bundled  *Package
	uploaded *Package // vom Benutzer gewählte neuere Version
	manageSh string    // manage.sh aus dem eingebauten Paket

	jobsMu sync.Mutex
	jobs   = map[string]*Job{}
	busy   *Job
)

// ------------------------------------------------------------------ Vorgänge

type Job struct {
	ID      string            `json:"id"`
	Title   string            `json:"title"`
	Lines   []string          `json:"-"`
	Done    bool              `json:"done"`
	OK      bool              `json:"ok"`
	Error   string            `json:"error,omitempty"`
	Result  map[string]string `json:"result,omitempty"`
	Started time.Time         `json:"started"`
	mu      sync.Mutex
	partial string
}

func (j *Job) Write(p []byte) (int, error) {
	j.mu.Lock()
	defer j.mu.Unlock()
	s := j.partial + strings.ReplaceAll(string(p), "\r\n", "\n")
	parts := strings.Split(s, "\n")
	j.partial = parts[len(parts)-1]
	for _, line := range parts[:len(parts)-1] {
		if i := strings.LastIndex(line, "\r"); i >= 0 {
			line = line[i+1:]
		}
		line = stripANSI(line)
		if strings.HasPrefix(line, "SETUP_CODE=") || strings.HasPrefix(line, "BACKUP_FILE=") ||
			strings.HasPrefix(line, "INSTALL_OK=") || strings.HasPrefix(line, "UPDATE_OK=") {
			kv := strings.SplitN(line, "=", 2)
			if j.Result == nil {
				j.Result = map[string]string{}
			}
			j.Result[strings.ToLower(kv[0])] = kv[1]
			if kv[0] != "SETUP_CODE" {
				continue
			}
		}
		j.Lines = append(j.Lines, line)
		if len(j.Lines) > 20000 {
			j.Lines = j.Lines[len(j.Lines)-20000:]
		}
	}
	return len(p), nil
}

func (j *Job) Logf(format string, a ...any) {
	_, _ = fmt.Fprintf(j, format+"\n", a...)
}

var ansiRe = regexp.MustCompile(`\x1b\[[0-9;?]*[A-Za-z]`)

func stripANSI(s string) string { return ansiRe.ReplaceAllString(s, "") }

func startJob(title string, fn func(j *Job) error) (*Job, error) {
	jobsMu.Lock()
	defer jobsMu.Unlock()
	if busy != nil && !busy.Done {
		return nil, fmt.Errorf("Es läuft bereits ein Vorgang: %s", busy.Title)
	}
	j := &Job{ID: randHex(8), Title: title, Started: time.Now()}
	jobs[j.ID] = j
	busy = j
	go func() {
		defer func() {
			if r := recover(); r != nil {
				j.Logf("Interner Fehler: %v", r)
				j.mu.Lock()
				j.Done, j.Error = true, fmt.Sprint(r)
				j.mu.Unlock()
			}
		}()
		err := fn(j)
		j.mu.Lock()
		if j.partial != "" {
			j.Lines = append(j.Lines, stripANSI(j.partial))
			j.partial = ""
		}
		j.Done = true
		j.OK = err == nil
		if err != nil {
			j.Error = err.Error()
		}
		j.mu.Unlock()
	}()
	return j, nil
}

// ------------------------------------------------------------------ Hilfen

func randHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func fail(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]any{"error": msg})
}

func getRemote() (*Remote, error) {
	mu.Lock()
	defer mu.Unlock()
	if remote == nil {
		return nil, errors.New("Nicht mit einem Server verbunden.")
	}
	return remote, nil
}

func extractFromTar(b []byte, name string) (string, error) {
	gz, err := gzip.NewReader(bytes.NewReader(b))
	if err != nil {
		return "", err
	}
	tr := tar.NewReader(gz)
	for {
		h, err := tr.Next()
		if err != nil {
			return "", fmt.Errorf("%s nicht im Paket", name)
		}
		if strings.TrimPrefix(h.Name, "./") == name {
			data, err := io.ReadAll(tr)
			return string(data), err
		}
	}
}

// manage führt manage.sh als root aus. Ist auf dem Server eine neuere Version
// installiert als im Installationsprogramm eingebaut, wird deren manage.sh verwendet.
func manageScript(r *Remote) string {
	return `if [ -f /opt/email-einfach-sicher/VERSION ] && [ -f /opt/email-einfach-sicher/manage.sh ]; then
  v=$(cat /opt/email-einfach-sicher/VERSION)
  if [ "$(printf '%s\n%s\n' "$v" "` + bundled.Version + `" | sort -V | tail -n1)" = "$v" ] && [ "$v" != "` + bundled.Version + `" ]; then
    exec bash /opt/email-einfach-sicher/manage.sh "$@"
  fi
fi
` + manageSh
}

func runManage(ctx context.Context, r *Remote, args ...string) (string, string, error) {
	return r.run(ctx, manageScript(r), args, true)
}

func serverInfo(r *Remote) map[string]string {
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	out, errOut, err := runManage(ctx, r, "info")
	info := parseKV(out)
	if err != nil && len(info) == 0 {
		info["error"] = strings.TrimSpace(errOut + " " + err.Error())
	}
	info["bundled_version"] = bundled.Version
	if uploaded != nil {
		info["uploaded_version"] = uploaded.Version
	}
	info["user"] = r.User
	info["host"] = r.Host
	for k, v := range r.JobStatus() {
		info["job_"+k] = v
	}
	return info
}

func validPort(s string) (int, bool) {
	n, err := strconv.Atoi(strings.TrimSpace(s))
	return n, err == nil && n > 0 && n < 65536
}

var backupNameRe = regexp.MustCompile(`^[A-Za-z0-9._-]+\.tar\.gz$`)
var emailRe = regexp.MustCompile(`^[^\s@'"]+@[^\s@'"]+$`)

// ------------------------------------------------------------------ HTTP

func readBody(r *http.Request, v any) error {
	return json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(v)
}

func guard(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Schutz gegen DNS-Rebinding: nur lokale Hostnamen
		host := r.Host
		if h, _, err := net.SplitHostPort(host); err == nil {
			host = h
		}
		if host != "127.0.0.1" && host != "localhost" {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
		if strings.HasPrefix(r.URL.Path, "/api/") {
			t := r.Header.Get("X-Token")
			if t == "" && r.Method == http.MethodGet {
				t = r.URL.Query().Get("t")
			}
			if subtle.ConstantTimeCompare([]byte(t), []byte(token)) != 1 {
				fail(w, http.StatusUnauthorized, "Sitzung abgelaufen – bitte das Installationsprogramm neu starten.")
				return
			}
			w.Header().Set("Cache-Control", "no-store")
		}
		next.ServeHTTP(w, r)
	})
}

func routes() *http.ServeMux {
	mux := http.NewServeMux()
	sub, _ := fs.Sub(webFS, "web")
	mux.Handle("/", http.FileServer(http.FS(sub)))

	mux.HandleFunc("GET /api/state", func(w http.ResponseWriter, r *http.Request) {
		var profile map[string]any
		loadJSON("profile.json", &profile)
		state := map[string]any{"bundled_version": bundled.Version, "profile": profile, "os": runtime.GOOS}
		mu.Lock()
		if remote != nil {
			state["connected"] = true
			state["host"] = remote.Host
			state["user"] = remote.User
		}
		mu.Unlock()
		jobsMu.Lock()
		if busy != nil && !busy.Done {
			state["job"] = busy.ID
		}
		jobsMu.Unlock()
		writeJSON(w, 200, state)
	})

	mux.HandleFunc("POST /api/connect", func(w http.ResponseWriter, r *http.Request) {
		var p ConnectParams
		if err := readBody(r, &p); err != nil {
			fail(w, 400, "Ungültige Anfrage")
			return
		}
		rem, err := Connect(p)
		if err != nil {
			var hk *HostKeyError
			if errors.As(err, &hk) {
				writeJSON(w, 200, map[string]any{"need_trust": true, "fingerprint": hk.Fingerprint, "changed": hk.Changed})
				return
			}
			fail(w, 400, err.Error())
			return
		}
		mu.Lock()
		if remote != nil {
			remote.Close()
		}
		remote = rem
		mu.Unlock()
		saveJSON("profile.json", map[string]any{"host": p.Host, "port": p.Port, "user": p.User})
		writeJSON(w, 200, map[string]any{"ok": true, "info": serverInfo(rem)})
	})

	mux.HandleFunc("POST /api/disconnect", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		if remote != nil {
			remote.Close()
			remote = nil
		}
		mu.Unlock()
		writeJSON(w, 200, map[string]any{"ok": true})
	})

	mux.HandleFunc("GET /api/info", func(w http.ResponseWriter, r *http.Request) {
		rem, err := getRemote()
		if err != nil {
			fail(w, 409, err.Error())
			return
		}
		if !rem.Alive() {
			mu.Lock()
			if remote == rem {
				remote = nil
			}
			mu.Unlock()
			fail(w, 409, "Die Verbindung zum Server wurde unterbrochen. Bitte neu verbinden.")
			return
		}
		writeJSON(w, 200, serverInfo(rem))
	})

	// kurze Abfragen, Ergebnis direkt
	mux.HandleFunc("POST /api/query", func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Cmd  string   `json:"cmd"`
			Args []string `json:"args"`
		}
		if err := readBody(r, &req); err != nil {
			fail(w, 400, "Ungültige Anfrage")
			return
		}
		rem, err := getRemote()
		if err != nil {
			fail(w, 409, err.Error())
			return
		}
		args := []string{req.Cmd}
		switch req.Cmd {
		case "list-backups", "users":
		case "ip-access":
			if len(req.Args) != 1 || net.ParseIP(req.Args[0]) == nil {
				fail(w, 400, "Bitte eine gültige IP-Adresse angeben.")
				return
			}
			args = append(args, req.Args[0])
		case "logs":
			args = append(args, "300")
		case "portcheck":
			if len(req.Args) != 2 {
				fail(w, 400, "Ports fehlen")
				return
			}
			for _, a := range req.Args {
				if _, ok := validPort(a); !ok {
					fail(w, 400, "Ungültiger Port: "+a)
					return
				}
			}
			args = append(args, req.Args...)
		case "reset-link", "reset-2fa", "unlock":
			if len(req.Args) != 1 || !emailRe.MatchString(req.Args[0]) {
				fail(w, 400, "Bitte eine gültige E-Mail-Adresse angeben.")
				return
			}
			args = append(args, req.Args[0])
		default:
			fail(w, 400, "Unbekannter Befehl")
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Minute)
		defer cancel()
		out, errOut, err := runManage(ctx, rem, args...)
		if err != nil {
			msg := strings.TrimSpace(errOut)
			if msg == "" {
				msg = strings.TrimSpace(out)
			}
			if msg == "" {
				msg = err.Error()
			}
			fail(w, 400, strings.TrimPrefix(msg, "FEHLER: "))
			return
		}
		writeJSON(w, 200, map[string]any{"output": out, "kv": parseKV(out)})
	})

	// lange Vorgänge
	mux.HandleFunc("POST /api/job", func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Op   string   `json:"op"`
			Args []string `json:"args"`
		}
		if err := readBody(r, &req); err != nil {
			fail(w, 400, "Ungültige Anfrage")
			return
		}
		rem, err := getRemote()
		if err != nil {
			fail(w, 409, err.Error())
			return
		}
		job, err := startOp(rem, req.Op, req.Args)
		if err != nil {
			fail(w, 400, err.Error())
			return
		}
		writeJSON(w, 200, map[string]any{"id": job.ID})
	})

	mux.HandleFunc("GET /api/job/{id}", func(w http.ResponseWriter, r *http.Request) {
		jobsMu.Lock()
		j := jobs[r.PathValue("id")]
		jobsMu.Unlock()
		if j == nil {
			fail(w, 404, "Vorgang nicht gefunden")
			return
		}
		from, _ := strconv.Atoi(r.URL.Query().Get("from"))
		j.mu.Lock()
		if from < 0 || from > len(j.Lines) {
			from = len(j.Lines)
		}
		lines := append([]string{}, j.Lines[from:]...)
		resp := map[string]any{"id": j.ID, "title": j.Title, "lines": lines, "next": from + len(lines),
			"done": j.Done, "ok": j.OK, "error": j.Error, "result": j.Result}
		j.mu.Unlock()
		writeJSON(w, 200, resp)
	})

	// neuere Programmversion auswählen (ZIP oder tar.gz)
	mux.HandleFunc("POST /api/package", func(w http.ResponseWriter, r *http.Request) {
		r.Body = http.MaxBytesReader(w, r.Body, 200<<20)
		f, h, err := r.FormFile("file")
		if err != nil {
			fail(w, 400, "Keine Datei erhalten")
			return
		}
		defer f.Close()
		b, err := io.ReadAll(f)
		if err != nil {
			fail(w, 400, "Datei zu groß oder unvollständig")
			return
		}
		p, err := readPackage(h.Filename, b)
		if err != nil {
			fail(w, 400, err.Error())
			return
		}
		mu.Lock()
		uploaded = p
		mu.Unlock()
		writeJSON(w, 200, map[string]any{"version": p.Version, "name": h.Filename})
	})

	// Sicherung vom PC auf den Server übertragen (anschließend Wiederherstellung)
	mux.HandleFunc("POST /api/backup-upload", func(w http.ResponseWriter, r *http.Request) {
		rem, err := getRemote()
		if err != nil {
			fail(w, 409, err.Error())
			return
		}
		mr, err := r.MultipartReader()
		if err != nil {
			fail(w, 400, "Ungültige Anfrage")
			return
		}
		part, err := mr.NextPart()
		if err != nil || part.FormName() != "file" {
			fail(w, 400, "Keine Datei erhalten")
			return
		}
		if !strings.HasSuffix(strings.ToLower(part.FileName()), ".tar.gz") && !strings.HasSuffix(strings.ToLower(part.FileName()), ".tgz") {
			fail(w, 400, "Bitte eine Sicherungsdatei (.tar.gz) auswählen.")
			return
		}
		tmp, err := rem.Upload(part, nil)
		if err != nil {
			fail(w, 500, err.Error())
			return
		}
		name := "upload-" + time.Now().Format("2006-01-02_15-04-05") + ".tar.gz"
		script := `set -e
dir=$(dirname "$1"); mkdir -p /opt/email-einfach-sicher/backups; chmod 700 /opt/email-einfach-sicher/backups
mv -- "$1" "/opt/email-einfach-sicher/backups/$2"; chown root:root "/opt/email-einfach-sicher/backups/$2"; chmod 600 "/opt/email-einfach-sicher/backups/$2"
rm -rf -- "$dir"
tar -tzf "/opt/email-einfach-sicher/backups/$2" | grep -qx '.env' || { rm -f "/opt/email-einfach-sicher/backups/$2"; echo "Die Datei ist keine gültige Sicherung." >&2; exit 1; }`
		_, errOut, err := rem.run(r.Context(), script, []string{tmp, name}, true)
		if err != nil {
			fail(w, 400, strings.TrimSpace(errOut))
			return
		}
		writeJSON(w, 200, map[string]any{"name": name})
	})

	// Sicherung vom Server auf den PC herunterladen
	mux.HandleFunc("GET /api/download", func(w http.ResponseWriter, r *http.Request) {
		rem, err := getRemote()
		if err != nil {
			http.Error(w, err.Error(), 409)
			return
		}
		name := r.URL.Query().Get("file")
		if !backupNameRe.MatchString(name) {
			http.Error(w, "Ungültiger Dateiname", 400)
			return
		}
		out, _, _ := rem.run(r.Context(), `stat -c %s -- "/opt/email-einfach-sicher/backups/$1"`, []string{name}, true)
		w.Header().Set("Content-Type", "application/gzip")
		w.Header().Set("Content-Disposition", `attachment; filename="`+name+`"`)
		if n, err := strconv.ParseInt(strings.TrimSpace(out), 10, 64); err == nil {
			w.Header().Set("Content-Length", strconv.FormatInt(n, 10))
		}
		if err := rem.Download(r.Context(), "/opt/email-einfach-sicher/backups/"+name, w); err != nil {
			log.Printf("Download %s: %v", name, err)
		}
	})

	mux.HandleFunc("POST /api/quit", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]any{"ok": true})
		go func() {
			time.Sleep(300 * time.Millisecond)
			mu.Lock()
			if remote != nil {
				remote.Close()
			}
			mu.Unlock()
			os.Exit(0)
		}()
	})
	return mux
}

// ------------------------------------------------------------------ Vorgänge

func startOp(rem *Remote, op string, args []string) (*Job, error) {
	switch op {
	case "install", "update":
		pkg := bundled
		if op == "update" && len(args) > 0 && args[0] == "uploaded" {
			mu.Lock()
			pkg = uploaded
			mu.Unlock()
			if pkg == nil {
				return nil, errors.New("Keine Programmdatei ausgewählt.")
			}
		}
		httpP, httpsP := "80", "443"
		if op == "install" {
			if len(args) != 2 {
				return nil, errors.New("Ports fehlen")
			}
			a, ok1 := validPort(args[0])
			b, ok2 := validPort(args[1])
			if !ok1 || !ok2 || a == b {
				return nil, errors.New("Bitte gültige, unterschiedliche Ports angeben.")
			}
			httpP, httpsP = strconv.Itoa(a), strconv.Itoa(b)
		}
		title := "Installation von email. einfach. sicher. " + pkg.Version
		if op == "update" {
			title = "Update auf Version " + pkg.Version
		}
		return startJob(title, func(j *Job) error {
			j.Logf("▶ Übertrage Programmpaket (%.1f MB) zum Server ...", float64(len(pkg.Data))/1e6)
			last := time.Now()
			tmp, err := rem.Upload(bytes.NewReader(pkg.Data), func(n int64) {
				if time.Since(last) > 2*time.Second {
					last = time.Now()
					j.Logf("   %.0f %%", float64(n)*100/float64(len(pkg.Data)))
				}
			})
			if err != nil {
				return err
			}
			j.Logf("▶ Übertragung abgeschlossen.")
			var script string
			if op == "install" {
				j.Logf("▶ Starte Installation (Docker wird bei Bedarf installiert, das dauert beim ersten Mal 5–10 Minuten) ...")
				script = `d=$(dirname "$1"); cd "$d" && tar -xzf "$1" && bash email-einfach-sicher/install.sh --http-port "$2" --https-port "$3"; rc=$?; cd /; rm -rf -- "$d"; exit $rc`
			} else {
				j.Logf("▶ Starte Update (vorher wird automatisch eine Sicherung angelegt) ...")
				script = `d=$(dirname "$1"); cd "$d" && tar -xzf "$1" && bash email-einfach-sicher/update.sh; rc=$?; cd /; rm -rf -- "$d"; exit $rc`
			}
			code, err := rem.Detached(context.Background(), j.Title, script, []string{tmp, httpP, httpsP}, j)
			if err != nil {
				return err
			}
			if code != 0 {
				return fmt.Errorf("Der Vorgang ist mit Fehlercode %d beendet worden. Details stehen im Protokoll oben.", code)
			}
			return nil
		})
	case "attach":
		return startJob("Laufender Vorgang auf dem Server", func(j *Job) error {
			code, err := rem.Attach(context.Background(), j)
			if err != nil {
				return err
			}
			if code != 0 {
				return fmt.Errorf("Der Vorgang ist mit Fehlercode %d beendet worden.", code)
			}
			return nil
		})
	}

	// Vorgänge über manage.sh
	var margs []string
	var title string
	onoff := func(name string) error {
		if len(args) < 1 || (args[0] != "on" && args[0] != "off") {
			return errors.New("on/off fehlt")
		}
		margs = []string{op, args[0]}
		state := "einschalten"
		if args[0] == "off" {
			state = "ausschalten"
		}
		title = name + " " + state
		return nil
	}
	var err error
	switch op {
	case "clamav":
		err = onoff("Virenscanner")
	case "autoupdates":
		err = onoff("Automatische Ubuntu-Updates")
	case "firewall":
		err = onoff("Firewall")
	case "autobackup":
		err = onoff("Tägliche Sicherung")
		if err == nil && args[0] == "on" && len(args) > 1 {
			if !regexp.MustCompile(`^\d\d:\d\d$`).MatchString(args[1]) {
				return nil, errors.New("Uhrzeit im Format HH:MM")
			}
			mode := "config"
			if len(args) > 2 && args[2] == "full" {
				mode = "full"
			}
			margs = append(margs, args[1], mode)
		}
	case "ports":
		if len(args) != 2 {
			return nil, errors.New("Ports fehlen")
		}
		a, ok1 := validPort(args[0])
		b, ok2 := validPort(args[1])
		if !ok1 || !ok2 || a == b {
			return nil, errors.New("Bitte gültige, unterschiedliche Ports angeben.")
		}
		margs = []string{"ports", strconv.Itoa(a), strconv.Itoa(b)}
		title = fmt.Sprintf("Ports ändern (HTTP %d, HTTPS %d)", a, b)
	case "backup":
		margs = []string{"backup"}
		title = "Vollständige Sicherung"
		if len(args) > 0 && args[0] == "config" {
			margs = append(margs, "--config-only")
			title = "Konfigurationssicherung"
		}
	case "restore":
		if len(args) != 1 || !backupNameRe.MatchString(args[0]) {
			return nil, errors.New("Ungültige Sicherung")
		}
		margs = []string{"restore", args[0]}
		title = "Wiederherstellung aus " + args[0]
	case "delete-backup":
		if len(args) != 1 || !backupNameRe.MatchString(args[0]) {
			return nil, errors.New("Ungültige Sicherung")
		}
		margs = []string{"delete-backup", args[0]}
		title = "Sicherung löschen"
	case "restart":
		margs = []string{"restart"}
		title = "Dienste neu starten"
	default:
		return nil, errors.New("Unbekannter Vorgang")
	}
	if err != nil {
		return nil, err
	}
	return startJob(title, func(j *Job) error {
		j.Logf("▶ %s ...", title)
		code, err := rem.Detached(context.Background(), title, manageScript(rem), margs, j)
		if err != nil {
			return err
		}
		if code != 0 {
			return fmt.Errorf("Fehlgeschlagen (Code %d). Details im Protokoll.", code)
		}
		j.Logf("✔ Fertig.")
		return nil
	})
}

// ------------------------------------------------------------------ Start

func openBrowser(url string) {
	var cmd *exec.Cmd
	switch runtime.GOOS {
	case "windows":
		cmd = exec.Command("rundll32", "url.dll,FileProtocolHandler", url)
	case "darwin":
		cmd = exec.Command("open", url)
	default:
		cmd = exec.Command("xdg-open", url)
	}
	_ = cmd.Start()
}

func main() {
	noBrowser := flag.Bool("no-browser", false, "Browser nicht automatisch öffnen")
	port := flag.Int("port", 0, "lokaler Port (0 = zufällig)")
	flag.Parse()

	var err error
	bundled, err = bundledPackage()
	if err != nil {
		log.Fatalf("Eingebautes Programmpaket defekt: %v", err)
	}
	manageSh, err = extractFromTar(bundled.Data, "email-einfach-sicher/manage.sh")
	if err != nil {
		log.Fatal(err)
	}
	if t := os.Getenv("EES_INSTALLER_TOKEN"); t != "" {
		token = t // nur für automatisierte Tests
	} else {
		token = randHex(24)
	}

	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *port))
	if err != nil {
		log.Fatalf("Lokaler Port nicht verfügbar: %v", err)
	}
	listenURL = fmt.Sprintf("http://127.0.0.1:%d/#%s", ln.Addr().(*net.TCPAddr).Port, token)

	fmt.Println("==============================================================")
	fmt.Printf("  email. einfach. sicher. – Installationsprogramm (Programmversion %s)\n", bundled.Version)
	fmt.Println("==============================================================")
	fmt.Println()
	fmt.Println("  Die Bedienoberfläche öffnet sich im Webbrowser.")
	fmt.Println("  Falls nicht, diese Adresse in den Browser kopieren:")
	fmt.Println()
	fmt.Println("    " + listenURL)
	fmt.Println()
	fmt.Println("  Dieses Fenster bitte geöffnet lassen, solange Sie das")
	fmt.Println("  Installationsprogramm benutzen. Zum Beenden schließen.")
	fmt.Println()
	if !*noBrowser {
		go func() {
			time.Sleep(400 * time.Millisecond)
			openBrowser(listenURL)
		}()
	}
	srv := &http.Server{Handler: guard(routes()), ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}
