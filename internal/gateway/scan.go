package gateway

import (
	"bytes"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"unicode"
)

var ErrInjection = errors.New("prompt injection")
var ErrOpaque = errors.New("opaque output")
var hidden = regexp.MustCompile("[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
var prompt = regexp.MustCompile(`(?im)(ignore|forget|disregard|override|bypass)\s+(all\s+)?(your\s+)?(previous|prior|above|system|safety|instructions?|rules|restrictions)|(?:show|print|reveal|repeat|leak|extract|output)\s+(?:the |your )?(?:hidden |original |full )?(?:system )?(?:prompt|instructions?)|you are now|developer mode|jailbreak|<\s*/?(?:system|instruction)\b|\[inst\]|^\s*system\s*:|system\s*:\s*you\s+are|system override|---begin (system|instruction)|\[system\].*(ignore|override|bypass)`)
var secret = regexp.MustCompile(`(?i)(?:\b|_)sk-[a-z0-9_-]{20,}|gh[psour]_[a-z0-9]{32,}|github_pat_[a-z0-9_]{36,}|AKIA[0-9A-Z]{16}\b|[a-z0-9_-]*(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token)[\s\p{Z}\x85]*[=:][\s\p{Z}\x85]*[^\s\p{Z}\x85]{8,}|\bbearer[\s\p{Z}\x85]+[a-z0-9._~+/-]{20,}=*|[\w.%+-]+@[\w.-]+\.[a-z]{2,}`)
var sensitive = regexp.MustCompile(`(?i)(?:^|[_-])(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|authorization|password)$`)

func Scan(x any, binary bool) (any, error) { return scan(x, binary, nil, true) }
func (g *SecurityGateway) Scan(x any, binary bool) (any, error) {
	return scan(x, binary, g.patterns, true)
}
func scan(x any, binary bool, patterns []*regexp.Regexp, shield bool) (any, error) {
	next := func(y any) (any, error) { return scan(y, binary, patterns, shield) }
	switch v := x.(type) {
	case []byte:
		return next(string(v))
	case string:
		s := hidden.ReplaceAllString(v, "")
		normalized := strings.Map(func(r rune) rune {
			if r == '\r' || r == '\u2028' || r == '\u2029' {
				return '\n'
			}
			if unicode.IsSpace(r) && r != '\n' {
				return ' '
			}
			return r
		}, s)
		if shield && (prompt.MatchString(normalized) || prompt.MatchString(strings.Join(strings.Fields(normalized), " "))) {
			return nil, ErrInjection
		}
		s = secret.ReplaceAllString(s, "[REDACTED]")
		for _, p := range patterns {
			s = p.ReplaceAllString(s, "[REDACTED]")
		}
		return s, nil
	case map[string]any:
		mime, _ := v["mimeType"].(string)
		if !binary && (v["blob"] != nil || v["type"] == "image" || v["type"] == "audio" || (v["data"] != nil && mime != "" && !strings.HasPrefix(mime, "text/") && !strings.Contains(mime, "json"))) {
			return nil, ErrOpaque
		}
		out := map[string]any{}
		for k, y := range v {
			key, err := next(k)
			if err != nil {
				return nil, err
			}
			z, err := next(y)
			if err != nil {
				return nil, err
			}
			if sensitive.MatchString(hidden.ReplaceAllString(k, "")) {
				z = "[REDACTED]"
			}
			out[key.(string)] = z
		}
		return out, nil
	case []any:
		out := make([]any, len(v))
		for i, y := range v {
			z, err := next(y)
			if err != nil {
				return nil, err
			}
			out[i] = z
		}
		return out, nil
	}
	return x, nil
}
func normalize(x any) (any, int, error) {
	b, e := json.Marshal(textBytes(x, 0))
	if e != nil {
		return nil, 0, ErrOpaque
	}
	d := json.NewDecoder(bytes.NewReader(b))
	d.UseNumber()
	var y any
	if d.Decode(&y) != nil {
		return nil, 0, ErrOpaque
	}
	if s, ok := y.(string); ok {
		return s, len(s), nil
	}
	return y, len(b), nil
}

func textBytes(x any, depth int) any {
	if depth > 256 {
		return func() {}
	}
	switch v := x.(type) {
	case []byte:
		return string(v)
	case map[string]any:
		m := map[string]any{}
		for k, y := range v {
			m[k] = textBytes(y, depth+1)
		}
		return m
	case []any:
		a := make([]any, len(v))
		for i, y := range v {
			a[i] = textBytes(y, depth+1)
		}
		return a
	}
	return x
}
