// bizdar-contracts validates the same schema artifacts and fixtures as Python.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"

	"github.com/santhosh-tekuri/jsonschema/v6"
)

type Case struct {
	Contract string `json:"contract"`
	File     string `json:"file"`
	Valid    bool   `json:"valid"`
}

func loadJSON(path string) (any, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return jsonschema.UnmarshalJSON(file)
}

func validate(root, contract string, value any) error {
	schemaPath, err := filepath.Abs(filepath.Join(root, "contracts", contract+".v1.json"))
	if err != nil {
		return err
	}
	compiler := jsonschema.NewCompiler()
	compiler.AssertFormat()
	schema, err := compiler.Compile(schemaPath)
	if err != nil {
		return err
	}
	return schema.Validate(value)
}

func run(root string) error {
	manifest, err := os.ReadFile(filepath.Join(root, "contracts", "fixtures", "manifest.json"))
	if err != nil {
		return err
	}
	var cases []Case
	if err := json.Unmarshal(manifest, &cases); err != nil {
		return err
	}
	if len(cases) == 0 {
		return fmt.Errorf("fixture manifest must not be empty")
	}
	for _, item := range cases {
		value, err := loadJSON(filepath.Join(root, "contracts", "fixtures", item.File))
		if err != nil {
			return err
		}
		validationError := validate(root, item.Contract, value)
		if (validationError == nil) != item.Valid {
			return fmt.Errorf("%s: expected valid=%v; validation=%v", item.File, item.Valid, validationError)
		}
	}
	fmt.Printf("Go: %d shared valid/invalid contract fixtures passed\n", len(cases))
	return nil
}

func main() {
	root := flag.String("root", ".", "repository root")
	flag.Parse()
	if err := run(*root); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
