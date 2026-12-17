package audit

import (
	"errors"
	"os"
	"syscall"
	"testing"
)

type full struct{ *os.File }

func (full) Write([]byte) (int, error) { return 0, syscall.ENOSPC }
func TestDiskFull(t *testing.T) {
	w, e := Open(t.TempDir() + "/audit")
	if e != nil {
		t.Fatal(e)
	}
	defer w.Close()
	w.file = full{w.file.(*os.File)}
	if !errors.Is(w.Write(Event{Event: "call_requested"}), ErrAuditUnavailable) || w.last.Seq != 0 {
		t.Fatal("failed write acknowledged")
	}
}
func BenchmarkDurableAppend(b *testing.B) {
	w, e := Open(b.TempDir() + "/audit")
	if e != nil {
		b.Fatal(e)
	}
	defer w.Close()
	for b.Loop() {
		if e = w.Write(Event{Event: "call_requested"}); e != nil {
			b.Fatal(e)
		}
	}
}
