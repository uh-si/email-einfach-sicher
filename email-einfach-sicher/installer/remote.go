package main

// SSH-Verbindung zum Ubuntu-Server: Anmeldung mit Passwort oder Schlüssel,
// Befehle mit sudo, Dateiübertragung über stdin/stdout (kein SFTP nötig).

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"
)

type HostKeyError struct {
	Fingerprint string
	Changed     bool
	Old         string
}

func (e *HostKeyError) Error() string {
	if e.Changed {
		return "Der Server-Schlüssel hat sich geändert"
	}
	return "Unbekannter Server"
}

type Remote struct {
	client   *ssh.Client
	Host     string
	Port     int
	User     string
	password string
	isRoot   bool
	mu       sync.Mutex
	stop     chan struct{}
}

func configDir() string {
	d, err := os.UserConfigDir()
	if err != nil {
		d = "."
	}
	d = filepath.Join(d, "email-einfach-sicher")
	_ = os.MkdirAll(d, 0o700)
	return d
}

func loadJSON(name string, v any) {
	b, err := os.ReadFile(filepath.Join(configDir(), name))
	if err == nil {
		_ = json.Unmarshal(b, v)
	}
}

func saveJSON(name string, v any) {
	b, _ := json.MarshalIndent(v, "", "  ")
	_ = os.WriteFile(filepath.Join(configDir(), name), b, 0o600)
}

func fingerprint(key ssh.PublicKey) string {
	sum := sha256.Sum256(key.Marshal())
	return "SHA256:" + strings.TrimRight(base64.StdEncoding.EncodeToString(sum[:]), "=")
}

// Vertrauen beim ersten Kontakt: der Fingerabdruck wird angezeigt und nach Bestätigung gespeichert.
func hostKeyCallback(hostport, trust string) ssh.HostKeyCallback {
	return func(_ string, _ net.Addr, key ssh.PublicKey) error {
		known := map[string]string{}
		loadJSON("known_hosts.json", &known)
		fp := fingerprint(key)
		old, ok := known[hostport]
		if ok && old == fp {
			return nil
		}
		if trust != "" && trust == fp {
			known[hostport] = fp
			saveJSON("known_hosts.json", known)
			return nil
		}
		return &HostKeyError{Fingerprint: fp, Changed: ok, Old: old}
	}
}

type ConnectParams struct {
	Host     string `json:"host"`
	Port     int    `json:"port"`
	User     string `json:"user"`
	Password string `json:"password"`
	Key      string `json:"key"` // privater Schlüssel (Inhalt), optional
	Trust    string `json:"trust"`
}

func Connect(p ConnectParams) (*Remote, error) {
	p.Host = strings.TrimSpace(p.Host)
	p.User = strings.TrimSpace(p.User)
	if p.Port == 0 {
		p.Port = 22
	}
	if p.Host == "" || p.User == "" {
		return nil, errors.New("Bitte IP-Adresse und Benutzername eingeben.")
	}
	hostport := net.JoinHostPort(strings.Trim(p.Host, "[]"), strconv.Itoa(p.Port))
	var auths []ssh.AuthMethod
	if strings.TrimSpace(p.Key) != "" {
		var signer ssh.Signer
		var err error
		signer, err = ssh.ParsePrivateKey([]byte(p.Key))
		var missing *ssh.PassphraseMissingError
		if errors.As(err, &missing) {
			signer, err = ssh.ParsePrivateKeyWithPassphrase([]byte(p.Key), []byte(p.Password))
		}
		if err != nil {
			return nil, fmt.Errorf("Der Schlüssel konnte nicht gelesen werden: %v", err)
		}
		auths = append(auths, ssh.PublicKeys(signer))
	}
	if p.Password != "" {
		pw := p.Password
		auths = append(auths, ssh.Password(pw),
			ssh.KeyboardInteractive(func(_, _ string, qs []string, _ []bool) ([]string, error) {
				ans := make([]string, len(qs))
				for i := range qs {
					ans[i] = pw
				}
				return ans, nil
			}))
	}
	if len(auths) == 0 {
		return nil, errors.New("Bitte Passwort oder Schlüssel angeben.")
	}
	conf := &ssh.ClientConfig{
		User:            p.User,
		Auth:            auths,
		HostKeyCallback: hostKeyCallback(hostport, p.Trust),
		Timeout:         15 * time.Second,
	}
	client, err := ssh.Dial("tcp", hostport, conf)
	if err != nil {
		var hk *HostKeyError
		if errors.As(err, &hk) {
			return nil, hk
		}
		msg := err.Error()
		switch {
		case strings.Contains(msg, "unable to authenticate"):
			return nil, errors.New("Anmeldung fehlgeschlagen: Benutzername oder Passwort falsch.")
		case strings.Contains(msg, "i/o timeout"), strings.Contains(msg, "no route"):
			return nil, fmt.Errorf("Server %s nicht erreichbar (Zeitüberschreitung). IP-Adresse, SSH-Port und Firewall prüfen.", hostport)
		case strings.Contains(msg, "connection refused"):
			return nil, fmt.Errorf("Verbindung abgelehnt: Auf %s läuft kein SSH-Dienst. Ist openssh-server installiert?", hostport)
		}
		return nil, fmt.Errorf("Verbindung fehlgeschlagen: %v", err)
	}
	r := &Remote{client: client, Host: p.Host, Port: p.Port, User: p.User, password: p.Password, stop: make(chan struct{})}
	go r.keepalive()
	out, _, err := r.run(context.Background(), "id -u", nil, false)
	if err != nil {
		r.Close()
		return nil, fmt.Errorf("Befehl auf dem Server fehlgeschlagen: %v", err)
	}
	r.isRoot = strings.TrimSpace(out) == "0"
	if !r.isRoot {
		_, errOut, err := r.run(context.Background(), "true", nil, true)
		if err != nil {
			r.Close()
			if strings.Contains(errOut, "not in the sudoers") || strings.Contains(errOut, "nicht in der sudoers") {
				return nil, fmt.Errorf("Der Benutzer %s darf keine Administrator-Befehle (sudo) ausführen. Bitte einen Benutzer mit sudo-Rechten verwenden.", p.User)
			}
			if p.Password == "" {
				return nil, errors.New("Für sudo wird das Passwort des Benutzers benötigt.")
			}
			return nil, fmt.Errorf("sudo fehlgeschlagen (Passwort falsch?): %s", strings.TrimSpace(errOut))
		}
	}
	return r, nil
}

func (r *Remote) keepalive() {
	t := time.NewTicker(20 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-r.stop:
			return
		case <-t.C:
			_, _, _ = r.client.SendRequest("keepalive@openssh.com", true, nil)
		}
	}
}

func (r *Remote) Close() {
	select {
	case <-r.stop:
	default:
		close(r.stop)
	}
	_ = r.client.Close()
}

func (r *Remote) Alive() bool {
	_, _, err := r.client.SendRequest("keepalive@openssh.com", true, nil)
	return err == nil
}

func shq(s string) string {
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

// command baut die Befehlszeile; mit asRoot wird sudo vorangestellt.
// Das Skript läuft in bash und liest nichts von stdin (dort steht ggf. das sudo-Passwort).
func (r *Remote) command(script string, args []string, asRoot bool, keepStdin bool) string {
	if !keepStdin {
		script = "exec </dev/null\n" + script
	}
	parts := []string{"bash", "-c", shq(script), "ees"}
	for _, a := range args {
		parts = append(parts, shq(a))
	}
	cmd := strings.Join(parts, " ")
	if asRoot && !r.isRoot {
		cmd = "LC_ALL=C.UTF-8 sudo -S -p '' -- " + cmd
	} else {
		cmd = "LC_ALL=C.UTF-8 " + cmd
	}
	return cmd
}

func (r *Remote) session(asRoot bool) (*ssh.Session, io.WriteCloser, error) {
	s, err := r.client.NewSession()
	if err != nil {
		return nil, nil, fmt.Errorf("Verbindung zum Server unterbrochen: %v", err)
	}
	in, err := s.StdinPipe()
	if err != nil {
		s.Close()
		return nil, nil, err
	}
	return s, in, nil
}

// run führt ein Skript aus und liefert stdout und stderr.
func (r *Remote) run(ctx context.Context, script string, args []string, asRoot bool) (string, string, error) {
	var out, errOut bytes.Buffer
	err := r.Stream(ctx, script, args, asRoot, &out, &errOut)
	return out.String(), errOut.String(), err
}

// Stream führt ein Skript aus und schreibt die Ausgabe laufend in die Writer.
func (r *Remote) Stream(ctx context.Context, script string, args []string, asRoot bool, stdout, stderr io.Writer) error {
	s, in, err := r.session(asRoot)
	if err != nil {
		return err
	}
	defer s.Close()
	s.Stdout = stdout
	s.Stderr = stderr
	if err := s.Start(r.command(script, args, asRoot, false)); err != nil {
		return err
	}
	if asRoot && !r.isRoot {
		_, _ = io.WriteString(in, r.password+"\n")
	}
	_ = in.Close()
	done := make(chan error, 1)
	go func() { done <- s.Wait() }()
	select {
	case err := <-done:
		return err
	case <-ctx.Done():
		_ = s.Signal(ssh.SIGTERM)
		_ = s.Close()
		return ctx.Err()
	}
}

// Upload schreibt Daten in eine neue temporäre Datei des Benutzers und liefert deren Pfad.
func (r *Remote) Upload(src io.Reader, progress func(n int64)) (string, error) {
	out, errOut, err := r.run(context.Background(), "umask 077; mktemp -d \"${TMPDIR:-/tmp}/ees-inst.XXXXXX\"", nil, false)
	if err != nil {
		return "", fmt.Errorf("Temporäres Verzeichnis: %v %s", err, errOut)
	}
	dir := strings.TrimSpace(out)
	if !strings.HasPrefix(dir, "/") {
		return "", errors.New("Temporäres Verzeichnis konnte nicht angelegt werden.")
	}
	path := dir + "/upload.tar.gz"
	s, in, err := r.session(false)
	if err != nil {
		return "", err
	}
	defer s.Close()
	var stderr bytes.Buffer
	s.Stderr = &stderr
	if err := s.Start("cat > " + shq(path)); err != nil {
		return "", err
	}
	var n int64
	buf := make([]byte, 256*1024)
	for {
		k, rerr := src.Read(buf)
		if k > 0 {
			if _, werr := in.Write(buf[:k]); werr != nil {
				return "", fmt.Errorf("Übertragung abgebrochen: %v", werr)
			}
			n += int64(k)
			if progress != nil {
				progress(n)
			}
		}
		if rerr == io.EOF {
			break
		}
		if rerr != nil {
			return "", rerr
		}
	}
	_ = in.Close()
	if err := s.Wait(); err != nil {
		return "", fmt.Errorf("Übertragung fehlgeschlagen: %v %s", err, stderr.String())
	}
	return path, nil
}

// Download gibt den Inhalt einer Datei (als root gelesen) aus.
func (r *Remote) Download(ctx context.Context, path string, w io.Writer) error {
	var errOut bytes.Buffer
	err := r.Stream(ctx, `cat -- "$1"`, []string{path}, true, w, &errOut)
	if err != nil {
		return fmt.Errorf("%v %s", err, strings.TrimSpace(errOut.String()))
	}
	return nil
}

// ------------------------------------------------------------------ Vorgänge im Hintergrund
//
// Lange Vorgänge (Installation, Update, Wiederherstellung ...) laufen auf dem Server
// losgelöst von der SSH-Verbindung weiter (setsid). Bricht die Verbindung ab, kann
// das Protokoll nach erneutem Verbinden weiter angezeigt werden.

const jobDir = "/var/lib/email-einfach-sicher-installer"

const detachedRunner = `set -u
export JOBDIR=` + jobDir + `
alive() { p=$(cat "$JOBDIR/pid" 2>/dev/null) && [ -n "$p" ] && grep -qa job.sh "/proc/$p/cmdline" 2>/dev/null; }
mkdir -p "$JOBDIR"; chmod 700 "$JOBDIR"
if alive; then
  echo "Auf dem Server läuft bereits ein Vorgang ($(cat "$JOBDIR/title" 2>/dev/null)). Bitte warten." >&2
  exit 97
fi
printf '%s' "$1" | base64 -d > "$JOBDIR/job.sh" || exit 98
printf '%s' "$2" > "$JOBDIR/title"
shift 2
: > "$JOBDIR/job.log"
# doppelt abgelöst: der Vorgang gehört danach init und überlebt einen Verbindungsabbruch
( setsid bash -c 'bash "$0" "$@" >> "$JOBDIR/job.log" 2>&1; echo "__EXIT__=$?" >> "$JOBDIR/job.log"' "$JOBDIR/job.sh" "$@" </dev/null >/dev/null 2>&1 &
  echo $! > "$JOBDIR/pid" )
PID=$(cat "$JOBDIR/pid")
exec tail -n +1 -F --pid="$PID" "$JOBDIR/job.log" 2>/dev/null
`

const attachRunner = `JOBDIR=` + jobDir + `
alive() { p=$(cat "$JOBDIR/pid" 2>/dev/null) && [ -n "$p" ] && grep -qa job.sh "/proc/$p/cmdline" 2>/dev/null; }
[ -f "$JOBDIR/job.log" ] || exit 96
if alive; then
  exec tail -n +1 -F --pid="$(cat "$JOBDIR/pid")" "$JOBDIR/job.log" 2>/dev/null
fi
cat "$JOBDIR/job.log"
`

const jobStatusScript = `JOBDIR=` + jobDir + `
alive() { p=$(cat "$JOBDIR/pid" 2>/dev/null) && [ -n "$p" ] && grep -qa job.sh "/proc/$p/cmdline" 2>/dev/null; }
if alive; then
  echo "running=1"; echo "title=$(cat "$JOBDIR/title" 2>/dev/null)"
else
  echo "running=0"
  [ -f "$JOBDIR/job.log" ] && echo "title=$(cat "$JOBDIR/title" 2>/dev/null)" && grep -a '^__EXIT__=' "$JOBDIR/job.log" | tail -n1 | sed 's/__EXIT__/exit/'
fi
`

func (r *Remote) Detached(ctx context.Context, title, script string, args []string, out io.Writer) (int, error) {
	full := append([]string{base64.StdEncoding.EncodeToString([]byte(script)), title}, args...)
	var errOut bytes.Buffer
	ew := io.MultiWriter(out, &errOut)
	pr, pw := io.Pipe()
	exit := -1
	done := make(chan struct{})
	go func() {
		defer close(done)
		sc := bufio.NewScanner(pr)
		sc.Buffer(make([]byte, 64*1024), 1024*1024)
		for sc.Scan() {
			line := sc.Text()
			if strings.HasPrefix(line, "__EXIT__=") {
				exit, _ = strconv.Atoi(strings.TrimPrefix(line, "__EXIT__="))
				continue
			}
			_, _ = io.WriteString(out, line+"\n")
		}
		_, _ = io.Copy(io.Discard, pr)
	}()
	err := r.Stream(ctx, detachedRunner, full, true, pw, ew)
	_ = pw.Close()
	<-done
	if exit >= 0 {
		return exit, nil
	}
	if err != nil {
		var ee *ssh.ExitError
		if errors.As(err, &ee) && ee.ExitStatus() == 97 {
			return -1, errors.New(strings.TrimSpace(errOut.String()))
		}
		return -1, fmt.Errorf("Verbindung unterbrochen – der Vorgang läuft auf dem Server weiter. Bitte neu verbinden. (%v)", err)
	}
	return -1, errors.New("Vorgang ohne Ergebnis beendet")
}

func (r *Remote) Attach(ctx context.Context, out io.Writer) (int, error) {
	exit := -1
	pr, pw := io.Pipe()
	done := make(chan struct{})
	go func() {
		defer close(done)
		sc := bufio.NewScanner(pr)
		sc.Buffer(make([]byte, 64*1024), 1024*1024)
		for sc.Scan() {
			line := sc.Text()
			if strings.HasPrefix(line, "__EXIT__=") {
				exit, _ = strconv.Atoi(strings.TrimPrefix(line, "__EXIT__="))
				continue
			}
			_, _ = io.WriteString(out, line+"\n")
		}
	}()
	err := r.Stream(ctx, attachRunner, nil, true, pw, io.Discard)
	_ = pw.Close()
	<-done
	if exit >= 0 {
		return exit, nil
	}
	return -1, err
}

func (r *Remote) JobStatus() map[string]string {
	out, _, _ := r.run(context.Background(), jobStatusScript, nil, true)
	return parseKV(out)
}

var kvRe = regexp.MustCompile(`^([a-z0-9_]+)=(.*)$`)

func parseKV(s string) map[string]string {
	m := map[string]string{}
	for _, line := range strings.Split(s, "\n") {
		if g := kvRe.FindStringSubmatch(strings.TrimRight(line, "\r")); g != nil {
			m[g[1]] = g[2]
		}
	}
	return m
}
