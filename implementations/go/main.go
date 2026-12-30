// Reads one protabyte.invoke/v0.1 request on standard input and writes one outcome.
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
)

func evaluate(data []byte) (outcome, error) {
	value, err := parseJSON(data)
	if err != nil {
		return nil, err
	}
	request, _ := value.(map[string]any)
	given, right := request["input"].(map[string]any)
	if !right {
		return nil, fmt.Errorf("the request needs an input object")
	}
	id, _ := request["capability"].(string)
	known, offered := capabilities[id]
	if !offered || request["version"] != known.version {
		return outcome{"kind": "unsupported"}, nil
	}
	in, problem := read(known.fields, given)
	if problem != nil {
		return problem, nil
	}
	return known.decide(in), nil
}

func main() {
	data, err := io.ReadAll(os.Stdin)
	if err == nil {
		var result outcome
		if result, err = evaluate(data); err == nil {
			err = json.NewEncoder(os.Stdout).Encode(result)
		}
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "invalid:", err)
		os.Exit(2)
	}
}
