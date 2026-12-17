package audit

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"strings"
	"sync"
	"syscall"
	"time"
)

var ErrAuditUnavailable = errors.New("audit unavailable")

type Event struct {
	BrokenSegment      string            `json:"broken_segment,omitempty"`
	LastValidHead      string            `json:"last_valid_head,omitempty"`
	Decisions          map[string]string `json:"decisions,omitempty"`
	SchemaVersion      int               `json:"schema_version"`
	Seq                uint64            `json:"seq"`
	Timestamp          string            `json:"timestamp"`
	Event              string            `json:"event"`
	CallID             string            `json:"call_id"`
	SessionID          string            `json:"session_id"`
	ToolName           string            `json:"tool_name"`
	RequestedRole      string            `json:"requested_role"`
	EffectiveRole      string            `json:"effective_role"`
	CallerID           string            `json:"caller_id"`
	IdentitySource     string            `json:"identity_source"`
	HopDepth           int               `json:"hop_depth"`
	MaxDelegationDepth *int              `json:"max_delegation_depth"`
	DeclaredProvenance string            `json:"declared_provenance"`
	Tainted            bool              `json:"tainted"`
	TaintSourceCallID  string            `json:"taint_source_call_id"`
	PolicyFingerprint  string            `json:"policy_fingerprint"`
	PolicyMode         string            `json:"policy_mode"`
	InputBytes         int               `json:"input_bytes"`
	OutputBytes        int               `json:"output_bytes"`
	PrevHash           string            `json:"prev_hash"`
	EntryHash          string            `json:"entry_hash"`
	Gate               string            `json:"gate"`
	Outcome            string            `json:"outcome"`
	Actor              string            `json:"actor"`
	Reason             string            `json:"reason"`
	OWASPRef           string            `json:"owasp_ref"`
}
type Sink interface{ Write(Event) error }

func (e Event) hash() string {
	e.EntryHash = ""
	b, _ := json.Marshal(e)
	return fmt.Sprintf("%x", sha256.Sum256(b))
}
func (e Event) Head() string { return fmt.Sprintf("%d:%s", e.Seq, e.EntryHash) }
func Read(path string) ([]Event, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var rows []Event
	r := bufio.NewReader(f)
	for {
		line, err := r.ReadBytes('\n')
		if err == io.EOF && len(line) == 0 {
			return rows, nil
		}
		var meta struct {
			Schema    int `json:"schema_version"`
			Seq       uint64
			EntryHash string `json:"entry_hash"`
			Timestamp json.RawMessage
			Event     string
		}
		if json.Unmarshal(line, &meta) == nil && meta.Schema < 2 && (meta.Seq == 0 || meta.EntryHash == "") && (meta.Timestamp != nil || meta.Event != "") {
			rows = append(rows, Event{SchemaVersion: 1, Event: meta.Event, Timestamp: strings.Trim(string(meta.Timestamp), "\"")})
			if err == io.EOF {
				return rows, nil
			}
			continue
		}
		if err != nil {
			return rows, io.ErrUnexpectedEOF
		}
		var e Event
		if json.Unmarshal(line, &e) != nil {
			return rows, ErrAuditUnavailable
		}
		if e.SchemaVersion == 2 {
			canonical, _ := json.Marshal(e)
			if !bytes.Equal(canonical, line[:len(line)-1]) {
				return rows, ErrAuditUnavailable
			}
		}
		rows = append(rows, e)
	}
}
func VerifyChain(path, expect string) error {
	rows, err := Read(path)
	if err != nil {
		return err
	}
	var last Event
	for _, e := range rows {
		if e.SchemaVersion != 2 || e.Seq != last.Seq+1 || e.PrevHash != last.EntryHash || e.EntryHash != e.hash() {
			return fmt.Errorf("broken chain at %d", last.Seq+1)
		}
		last = e
	}
	if expect == "" {
		b, err := os.ReadFile(path + ".head")
		if err != nil {
			return fmt.Errorf("missing or unreadable audit head: %w", err)
		}
		expect = strings.TrimSpace(string(b))
		if err == nil && expect == "" {
			return ErrAuditUnavailable
		}
	}
	if expect != "" && expect != last.Head() {
		return fmt.Errorf("head mismatch")
	}
	return nil
}

type Writer struct {
	mu   sync.Mutex
	file interface {
		io.WriteCloser
		Sync() error
		Name() string
	}
	last   Event
	failed bool
}

func (w *Writer) Close() error { return w.file.Close() }
func Open(path string) (*Writer, error) {
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
	if err != nil {
		return nil, err
	}
	if syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil {
		f.Close()
		return nil, ErrAuditUnavailable
	}
	w := &Writer{file: f}
	rows, readErr := Read(path)
	if len(rows) > 0 && rows[0].SchemaVersion != 2 {
		f.Close()
		return nil, fmt.Errorf("use a new file for v2")
	}
	if readErr != nil && !errors.Is(readErr, io.ErrUnexpectedEOF) && !errors.Is(readErr, ErrAuditUnavailable) {
		f.Close()
		return nil, readErr
	}
	var prev Event
	for _, row := range rows {
		if row.SchemaVersion != 2 || row.Seq != w.last.Seq+1 || row.PrevHash != w.last.EntryHash || row.EntryHash != row.hash() {
			readErr = ErrAuditUnavailable
			break
		}
		prev, w.last = w.last, row
	}
	b, err := os.ReadFile(path + ".head")
	if err != nil && !os.IsNotExist(err) {
		f.Close()
		return nil, err
	}
	head := strings.TrimSpace(string(b))
	if readErr == nil && (os.IsNotExist(err) || head == w.last.Head() || w.last.Seq > 0 && head == prev.Head()) {
		if head != w.last.Head() {
			if err = w.checkpoint(w.last); err != nil {
				f.Close()
				return nil, err
			}
		}
		return w, nil
	}
	last := w.last.Head()
	defer f.Close()
	backup := fmt.Sprintf("%s.broken-%d", path, time.Now().UnixNano())
	if err = os.Rename(path, backup); err != nil {
		return nil, err
	}
	if err = os.Rename(path+".head", backup+".head"); err != nil && !os.IsNotExist(err) {
		return nil, err
	}
	w, err = Open(path)
	if err != nil {
		return nil, err
	}
	if err = w.Write(Event{Event: "chain_break", BrokenSegment: backup, LastValidHead: last}); err != nil {
		w.Close()
		return nil, err
	}
	return w, nil
}
func (w *Writer) Write(e Event) error {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.failed {
		return ErrAuditUnavailable
	}
	e.Seq = w.last.Seq + 1
	e.SchemaVersion = 2
	e.Timestamp = time.Now().UTC().Format(time.RFC3339Nano)
	e.PrevHash = w.last.EntryHash
	e.EntryHash = e.hash()
	b, _ := json.Marshal(e)
	if len(b) > 65536 {
		return ErrAuditUnavailable
	}
	if _, err := w.file.Write(append(b, '\n')); err != nil || w.file.Sync() != nil {
		w.failed = true
		return ErrAuditUnavailable
	}
	if err := w.checkpoint(e); err != nil {
		return err
	}
	w.last = e
	return nil
}
func (w *Writer) checkpoint(e Event) error {
	path := w.file.Name() + ".head"
	tmp, err := os.CreateTemp(pathDir(path), ".head-*")
	if err != nil {
		w.failed = true
		return ErrAuditUnavailable
	}
	defer os.Remove(tmp.Name())
	_, err = tmp.WriteString(e.Head())
	syncErr := tmp.Sync()
	if tmp.Close() != nil || err != nil || syncErr != nil || os.Rename(tmp.Name(), path) != nil {
		w.failed = true
		return ErrAuditUnavailable
	}
	return nil
}
func pathDir(s string) string {
	if i := strings.LastIndexByte(s, '/'); i >= 0 {
		return s[:i+1]
	}
	return "."
}

type Socket string

func (s Socket) Write(e Event) error {
	conn, err := net.DialTimeout("unix", string(s), time.Second)
	if err != nil {
		return ErrAuditUnavailable
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(5 * time.Second))
	var ack [3]byte
	if json.NewEncoder(conn).Encode(e) != nil {
		return ErrAuditUnavailable
	}
	if _, err = io.ReadFull(conn, ack[:]); err != nil || !bytes.Equal(ack[:], []byte("OK\n")) {
		return ErrAuditUnavailable
	}
	return nil
}
func Listen(path string) (net.Listener, error) {
	info, err := os.Lstat(path)
	if err == nil && info.Mode()&os.ModeSocket != 0 {
		conn, e := net.DialTimeout("unix", path, time.Second)
		if e == nil {
			conn.Close()
			return nil, errors.New("audit daemon already listening")
		}
		if errors.Is(e, syscall.ECONNREFUSED) {
			if now, e := os.Lstat(path); e == nil && os.SameFile(info, now) {
				if err = os.Remove(path); err != nil {
					return nil, err
				}
			}
		}
	}
	return net.Listen("unix", path)
}
func Serve(l net.Listener, w Sink) error {
	var wg sync.WaitGroup
	defer wg.Wait()
	for {
		c, err := l.Accept()
		if err != nil {
			return err
		}
		wg.Go(func() {
			defer c.Close()
			c.SetDeadline(time.Now().Add(5 * time.Second))
			var e Event
			if json.NewDecoder(io.LimitReader(c, 65537)).Decode(&e) == nil && w.Write(e) == nil {
				io.WriteString(c, "OK\n")
			}
		})
	}
}
