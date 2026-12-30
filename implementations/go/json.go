package main

import (
	"errors"
	"math/big"
	"strconv"
	"unicode/utf16"
	"unicode/utf8"
)

// The standard decoder keeps the last of two equal names and replaces broken text. The profile refuses both.
var errJSON = errors.New("the request cannot be read")

const maxDepth = 64

// A value is nil, bool, string, *big.Int, notWhole, []any or map[string]any.
type notWhole struct{}

type reader struct {
	text  string
	at    int
	depth int
}

func parseJSON(data []byte) (any, error) {
	if !utf8.Valid(data) {
		return nil, errJSON
	}
	r := &reader{text: string(data)}
	value, err := r.value()
	if err != nil {
		return nil, err
	}
	if r.space(); r.at != len(r.text) {
		return nil, errJSON
	}
	return value, nil
}

func (r *reader) space() {
	for r.at < len(r.text) && (r.text[r.at] == ' ' || r.text[r.at] == '\t' || r.text[r.at] == '\n' || r.text[r.at] == '\r') {
		r.at++
	}
}

func (r *reader) take(token string) bool {
	if len(r.text)-r.at >= len(token) && r.text[r.at:r.at+len(token)] == token {
		r.at += len(token)
		return true
	}
	return false
}

func (r *reader) value() (any, error) {
	r.space()
	switch {
	case r.take("null"):
		return nil, nil
	case r.take("true"):
		return true, nil
	case r.take("false"):
		return false, nil
	case r.take(`"`):
		return r.str()
	case r.take("["):
		return r.list()
	case r.take("{"):
		return r.object()
	}
	return r.number()
}

func (r *reader) enter() error {
	if r.depth++; r.depth > maxDepth {
		return errJSON
	}
	return nil
}

func (r *reader) list() (any, error) {
	if err := r.enter(); err != nil {
		return nil, err
	}
	defer func() { r.depth-- }()
	items := []any{}
	if r.space(); r.take("]") {
		return items, nil
	}
	for {
		item, err := r.value()
		if err != nil {
			return nil, err
		}
		items = append(items, item)
		if r.space(); r.take("]") {
			return items, nil
		}
		if !r.take(",") {
			return nil, errJSON
		}
	}
}

func (r *reader) object() (any, error) {
	if err := r.enter(); err != nil {
		return nil, err
	}
	defer func() { r.depth-- }()
	members := map[string]any{}
	if r.space(); r.take("}") {
		return members, nil
	}
	for {
		if r.space(); !r.take(`"`) {
			return nil, errJSON
		}
		name, err := r.str()
		if err != nil {
			return nil, err
		}
		if _, twice := members[name]; twice {
			return nil, errJSON
		}
		if r.space(); !r.take(":") {
			return nil, errJSON
		}
		if members[name], err = r.value(); err != nil {
			return nil, err
		}
		if r.space(); r.take("}") {
			return members, nil
		}
		if !r.take(",") {
			return nil, errJSON
		}
	}
}

func (r *reader) str() (string, error) {
	var out []byte
	for r.at < len(r.text) {
		c := r.text[r.at]
		r.at++
		switch {
		case c == '"':
			return string(out), nil
		case c < 0x20:
			return "", errJSON
		case c != '\\':
			out = append(out, c)
		default:
			char, err := r.escape()
			if err != nil {
				return "", err
			}
			out = utf8.AppendRune(out, char)
		}
	}
	return "", errJSON
}

func (r *reader) escape() (rune, error) {
	if r.at == len(r.text) {
		return 0, errJSON
	}
	c := r.text[r.at]
	r.at++
	switch c {
	case '"', '\\', '/':
		return rune(c), nil
	case 'b':
		return '\b', nil
	case 'f':
		return '\f', nil
	case 'n':
		return '\n', nil
	case 'r':
		return '\r', nil
	case 't':
		return '\t', nil
	case 'u':
		first, err := r.hex()
		if err != nil || !utf16.IsSurrogate(first) {
			return first, err
		}
		if !r.take(`\u`) {
			return 0, errJSON
		}
		second, err := r.hex()
		if err != nil {
			return 0, err
		}
		if char := utf16.DecodeRune(first, second); char != utf8.RuneError {
			return char, nil
		}
	}
	return 0, errJSON
}

func (r *reader) hex() (rune, error) {
	if len(r.text)-r.at < 4 {
		return 0, errJSON
	}
	value, err := strconv.ParseUint(r.text[r.at:r.at+4], 16, 16)
	if err != nil {
		return 0, errJSON
	}
	r.at += 4
	return rune(value), nil
}

func (r *reader) digits() int {
	start := r.at
	for r.at < len(r.text) && r.text[r.at] >= '0' && r.text[r.at] <= '9' {
		r.at++
	}
	return r.at - start
}

func (r *reader) number() (any, error) {
	start := r.at
	r.take("-")
	first := r.at
	if n := r.digits(); n == 0 || n > 1 && r.text[first] == '0' {
		return nil, errJSON
	}
	end := r.at
	if r.take(".") && r.digits() == 0 {
		return nil, errJSON
	}
	if r.take("e") || r.take("E") {
		if !r.take("+") {
			r.take("-")
		}
		if r.digits() == 0 {
			return nil, errJSON
		}
	}
	if r.at != end {
		return notWhole{}, nil
	}
	whole, _ := new(big.Int).SetString(r.text[start:end], 10)
	return whole, nil
}
