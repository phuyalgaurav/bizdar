// Package contracts embeds the checked-in wire schemas for offline validation.
package contracts

import (
	"bytes"
	"embed"
	"fmt"
	"sync"

	"github.com/santhosh-tekuri/jsonschema/v6"
)

//go:embed jobs/*.v1.json intelligence/score-job-input.v1.json
var schemas embed.FS

var validators sync.Map

// Validate rejects unknown fields and coercions before decoding typed messages.
func Validate(name string, data []byte) error {
	cached, ok := validators.Load(name)
	if !ok {
		raw, err := schemas.ReadFile(name + ".v1.json")
		if err != nil {
			return fmt.Errorf("unknown embedded contract %q", name)
		}
		value, err := jsonschema.UnmarshalJSON(bytes.NewReader(raw))
		if err != nil {
			return err
		}
		compiler := jsonschema.NewCompiler()
		compiler.AssertFormat()
		uri := "https://bizdar.invalid/contracts/" + name + ".v1.json"
		if err := compiler.AddResource(uri, value); err != nil {
			return err
		}
		schema, err := compiler.Compile(uri)
		if err != nil {
			return err
		}
		cached, _ = validators.LoadOrStore(name, schema)
	}
	value, err := jsonschema.UnmarshalJSON(bytes.NewReader(data))
	if err != nil {
		return err
	}
	return cached.(*jsonschema.Schema).Validate(value)
}
