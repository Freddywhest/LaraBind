package main

import (
	"encoding/json"
	"fmt"
	"go/ast"
	"go/format"
	"go/parser"
	"go/token"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
)

type pkg struct {
	Dir, ImportPath, Name string
	GoFiles, CgoFiles     []string
}

type declaration struct {
	Source     string   `json:"source,omitempty"`
	Line       int      `json:"line,omitempty"`
	Contextual bool     `json:"contextual,omitempty"`
	Receiver   string   `json:"receiver,omitempty"`
	Name       string   `json:"name"`
	Params     []string `json:"params"`
	Result     string   `json:"result,omitempty"`
	Fallible   bool     `json:"fallible,omitempty"`
	Reason     string   `json:"reason,omitempty"`
}

type fieldEntry struct {
	Name string `json:"name"`
	Type string `json:"type"`
}

type variantEntry struct {
	Name  string `json:"name"`
	Value any    `json:"value,omitempty"`
}

type typeEntry struct {
	Kind     string         `json:"kind"`
	Name     string         `json:"name"`
	Fields   []fieldEntry   `json:"fields,omitempty"`
	Backing  string         `json:"backing,omitempty"`
	Variants []variantEntry `json:"variants,omitempty"`
}

func canonicalOptional(inner string) string {
	switch inner {
	case "i64":
		return "optional_i64"
	case "text":
		return "optional_text"
	default:
		return "optional<" + inner + ">"
	}
}

func canonicalList(inner string) string {
	switch inner {
	case "i64":
		return "list_i64"
	case "text":
		return "list_text"
	default:
		return "list<" + inner + ">"
	}
}

func canonicalMap(key, val string) string {
	if key == "text" && val == "text" {
		return "map_text"
	}
	return "map<" + key + "," + val + ">"
}

func parseType(expr ast.Expr, timeAliases map[string]bool, depth int) string {
	if depth > 16 {
		return ""
	}
	switch node := expr.(type) {
	case *ast.Ident:
		switch node.Name {
		case "bool":
			return "bool"
		case "int8":
			return "i8"
		case "int16":
			return "i16"
		case "int32":
			return "i32"
		case "int64":
			return "i64"
		case "uint8":
			return "u8"
		case "uint16":
			return "u16"
		case "uint32":
			return "u32"
		case "uint64":
			return "u64"
		case "float32":
			return "f32"
		case "float64":
			return "f64"
		case "string":
			return "text"
		}
		if ast.IsExported(node.Name) {
			return "ref:go:" + node.Name
		}
	case *ast.SelectorExpr:
		if pkgIdent, ok := node.X.(*ast.Ident); ok && timeAliases[pkgIdent.Name] && node.Sel.Name == "Time" {
			return "instant"
		}
	case *ast.MapType:
		key := parseType(node.Key, timeAliases, depth+1)
		if key != "text" && key != "i64" {
			return ""
		}
		val := parseType(node.Value, timeAliases, depth+1)
		if val == "" || val == "unit" {
			return ""
		}
		return canonicalMap(key, val)
	case *ast.ArrayType:
		if node.Len != nil {
			return ""
		}
		if element, ok := node.Elt.(*ast.Ident); ok && element.Name == "byte" {
			return "bytes"
		}
		inner := parseType(node.Elt, timeAliases, depth+1)
		if inner == "" || inner == "unit" {
			return ""
		}
		return canonicalList(inner)
	case *ast.StarExpr:
		inner := parseType(node.X, timeAliases, depth+1)
		if inner == "" || inner == "unit" {
			return ""
		}
		return canonicalOptional(inner)
	}
	return ""
}

func signature(fn *ast.FuncDecl, timeAliases, bindingAliases map[string]bool) declaration {
	entry := declaration{Name: fn.Name.Name, Params: []string{}, Result: "unit"}
	if fn.Recv != nil {
		owner, ok := fn.Recv.List[0].Type.(*ast.Ident)
		if !ok || !owner.IsExported() {
			entry.Reason = "Go methods require an exported non-pointer value receiver"
			return entry
		}
		entry.Receiver = "value"
		entry.Params = append(entry.Params, "ref:go:"+owner.Name)
	}
	if fn.Type.TypeParams.NumFields() != 0 {
		entry.Reason = "generic Go functions require specialization"
		return entry
	}
	for index, field := range fn.Type.Params.List {
		if index == 0 && fn.Recv == nil && len(field.Names) <= 1 {
			if sel, ok := field.Type.(*ast.SelectorExpr); ok && sel.Sel.Name == "Invoker" {
				if pkg, ok := sel.X.(*ast.Ident); ok && bindingAliases[pkg.Name] {
					entry.Contextual = true
					continue
				}
			}
		}
		tag := parseType(field.Type, timeAliases, 0)
		if tag == "" {
			entry.Reason = "unsupported Go parameter type"
			return entry
		}
		for i := 0; i < max(1, len(field.Names)); i++ {
			entry.Params = append(entry.Params, tag)
		}
	}
	if fn.Type.Results.NumFields() == 0 {
		return entry
	}
	outputs := fn.Type.Results.List
	last, named := outputs[len(outputs)-1].Type.(*ast.Ident)
	entry.Fallible = named && last.Name == "error" && len(outputs[len(outputs)-1].Names) <= 1
	if entry.Fallible {
		outputs = outputs[:len(outputs)-1]
	}
	if len(outputs) > 1 || (len(outputs) == 1 && len(outputs[0].Names) > 1) {
		entry.Reason = "multiple Go values are unsupported"
	} else if len(outputs) == 1 {
		entry.Result = parseType(outputs[0].Type, timeAliases, 0)
		if entry.Result == "" {
			entry.Reason = "unsupported Go result type"
		}
	}
	return entry
}

type directiveState int

const (
	directiveNone directiveState = iota
	directiveIgnore
	directiveMalformed
)

func classifyDoc(doc *ast.CommentGroup) directiveState {
	if doc == nil {
		return directiveNone
	}
	state := directiveNone
	for _, comment := range doc.List {
		text := strings.TrimSpace(comment.Text)
		if text == "//larabind:ignore" || text == "//polybind:ignore" {
			if state != directiveMalformed {
				state = directiveIgnore
			}
		} else if strings.HasPrefix(text, "//larabind:") || strings.HasPrefix(text, "//polybind:") {
			return directiveMalformed
		}
	}
	return state
}

func extractConstLiteral(expr ast.Expr, backing string) (any, bool) {
	if backing == "text" {
		lit, ok := expr.(*ast.BasicLit)
		if !ok || lit.Kind != token.STRING {
			return nil, false
		}
		val, err := strconv.Unquote(lit.Value)
		return val, err == nil
	}
	if backing == "i64" {
		sign := int64(1)
		target := expr
		if unary, ok := expr.(*ast.UnaryExpr); ok && (unary.Op == token.SUB || unary.Op == token.ADD) {
			if unary.Op == token.SUB {
				sign = -1
			}
			target = unary.X
		}
		lit, ok := target.(*ast.BasicLit)
		if !ok || lit.Kind != token.INT {
			return nil, false
		}
		val, err := strconv.ParseInt(lit.Value, 0, 64)
		if err != nil {
			return nil, false
		}
		return sign * val, true
	}
	return nil, false
}

func run() error {
	if len(os.Args) != 2 {
		return fmt.Errorf("usage: larabind-go-discover PACKAGE_DIR")
	}
	goTool := os.Getenv("GO")
	if goTool == "" {
		goTool = "go"
	}
	list := exec.Command(goTool, "list", "-mod=readonly", "-json", ".")
	list.Dir = os.Args[1]
	list.Stderr = os.Stderr
	data, err := list.Output()
	if err != nil {
		return err
	}
	var source pkg
	if err := json.Unmarshal(data, &source); err != nil {
		return err
	}
	if source.Name == "main" || source.ImportPath == "command-line-arguments" {
		return fmt.Errorf("Go discovery requires an importable module package")
	}

	type parsedFile struct {
		ast            *ast.File
		timeAliases    map[string]bool
		bindingAliases map[string]bool
	}
	files := []parsedFile{}
	positions := token.NewFileSet()
	for _, name := range append(source.GoFiles, source.CgoFiles...) {
		file, err := parser.ParseFile(positions, filepath.Join(source.Dir, name), nil, parser.ParseComments)
		if err != nil {
			return err
		}
		aliases := map[string]bool{}
		bindingAliases := map[string]bool{}
		for _, imp := range file.Imports {
			importPath, err := strconv.Unquote(imp.Path.Value)
			if err == nil && importPath == "larabind.local/go-adapter/binding" {
				name := "binding"
				if imp.Name != nil {
					name = imp.Name.Name
				}
				bindingAliases[name] = true
			}
			if err == nil && importPath == "time" {
				if imp.Name == nil {
					aliases["time"] = true
				} else if imp.Name.Name != "_" && imp.Name.Name != "." {
					aliases[imp.Name.Name] = true
				}
			}
		}
		files = append(files, parsedFile{ast: file, timeAliases: aliases, bindingAliases: bindingAliases})
	}

	exports := []declaration{}
	types := []typeEntry{}
	excludedTypes := []string{}
	enumCandidates := map[string]string{} // typeName -> "text" | "i64"
	enumOrder := []string{}
	enumVariants := map[string][]variantEntry{}

	// Pass 1: types and functions
	for _, pf := range files {
		for _, node := range pf.ast.Decls {
			switch decl := node.(type) {
			case *ast.FuncDecl:
				if !decl.Name.IsExported() {
					continue
				}
				fnName := decl.Name.Name
				if decl.Recv != nil {
					var receiver strings.Builder
					if err := format.Node(&receiver, token.NewFileSet(), decl.Recv.List[0].Type); err != nil {
						return err
					}
					fnName = receiver.String() + "." + fnName
				}
				switch classifyDoc(decl.Doc) {
				case directiveIgnore:
					continue
				case directiveMalformed:
					exports = append(exports, declaration{Name: fnName, Reason: "malformed Go ignore directive"})
					continue
				}
				entry := signature(decl, pf.timeAliases, pf.bindingAliases)
				entry.Name = fnName
				// Ignore //line directives. Navigate to the physical declaration.
				pos := positions.PositionFor(decl.Name.Pos(), false)
				entry.Source, entry.Line = pos.Filename, pos.Line
				exports = append(exports, entry)

			case *ast.GenDecl:
				if decl.Tok != token.TYPE {
					continue
				}
				groupDoc := classifyDoc(decl.Doc)
				for _, spec := range decl.Specs {
					ts, ok := spec.(*ast.TypeSpec)
					if !ok || !ts.Name.IsExported() {
						continue
					}
					specDoc := classifyDoc(ts.Doc)
					if groupDoc == directiveMalformed || specDoc == directiveMalformed {
						excludedTypes = append(excludedTypes, ts.Name.Name)
						exports = append(exports, declaration{Name: ts.Name.Name, Reason: "malformed Go ignore directive"})
						continue
					}
					if groupDoc == directiveIgnore || specDoc == directiveIgnore {
						excludedTypes = append(excludedTypes, ts.Name.Name)
						continue
					}
					if ts.TypeParams.NumFields() != 0 || ts.Assign.IsValid() {
						continue
					}
					switch underlying := ts.Type.(type) {
					case *ast.StructType:
						if underlying.Fields.NumFields() == 0 {
							continue
						}
						fields := []fieldEntry{}
						eligible := true
						for _, f := range underlying.Fields.List {
							if len(f.Names) == 0 {
								eligible = false
								break
							}
							ftag := parseType(f.Type, pf.timeAliases, 0)
							if ftag == "" || ftag == "unit" {
								eligible = false
								break
							}
							for _, ident := range f.Names {
								if !ident.IsExported() {
									eligible = false
									break
								}
								fields = append(fields, fieldEntry{Name: ident.Name, Type: ftag})
							}
							if !eligible {
								break
							}
						}
						if eligible && len(fields) > 0 {
							types = append(types, typeEntry{
								Kind:   "record",
								Name:   ts.Name.Name,
								Fields: fields,
							})
						}
					case *ast.Ident:
						if underlying.Name == "string" {
							enumCandidates[ts.Name.Name] = "text"
							enumOrder = append(enumOrder, ts.Name.Name)
						} else if underlying.Name == "int64" {
							enumCandidates[ts.Name.Name] = "i64"
							enumOrder = append(enumOrder, ts.Name.Name)
						}
					}
				}
			}
		}
	}

	// Pass 2: collect typed enum constants for enumCandidates
	for _, pf := range files {
		for _, node := range pf.ast.Decls {
			decl, ok := node.(*ast.GenDecl)
			if !ok || decl.Tok != token.CONST || classifyDoc(decl.Doc) == directiveIgnore {
				continue
			}
			for _, spec := range decl.Specs {
				vs, ok := spec.(*ast.ValueSpec)
				if !ok || classifyDoc(vs.Doc) == directiveIgnore || vs.Type == nil {
					continue
				}
				typeIdent, ok := vs.Type.(*ast.Ident)
				if !ok {
					continue
				}
				backing, exists := enumCandidates[typeIdent.Name]
				if !exists || len(vs.Names) != len(vs.Values) {
					continue
				}
				for idx, ident := range vs.Names {
					if !ident.IsExported() {
						continue
					}
					val, ok := extractConstLiteral(vs.Values[idx], backing)
					if !ok {
						continue
					}
					variantName := strings.TrimPrefix(ident.Name, typeIdent.Name)
					if variantName == "" || (variantName[0] >= '0' && variantName[0] <= '9') {
						variantName = ident.Name
					} else if strings.HasPrefix(variantName, "_") && len(variantName) > 1 {
						variantName = variantName[1:]
					}
					enumVariants[typeIdent.Name] = append(enumVariants[typeIdent.Name], variantEntry{
						Name:  variantName,
						Value: val,
					})
				}
			}
		}
	}

	for _, name := range enumOrder {
		variants := enumVariants[name]
		if len(variants) == 0 {
			continue
		}
		seenNames := map[string]bool{}
		seenVals := map[any]bool{}
		valid := true
		for _, v := range variants {
			if seenNames[v.Name] || seenVals[v.Value] {
				valid = false
				break
			}
			seenNames[v.Name] = true
			seenVals[v.Value] = true
		}
		if valid {
			types = append(types, typeEntry{
				Kind:     "enum",
				Name:     name,
				Backing:  enumCandidates[name],
				Variants: variants,
			})
		}
	}

	return json.NewEncoder(os.Stdout).Encode(map[string]any{
		"package":        source.ImportPath,
		"declarations":   exports,
		"types":          types,
		"excluded_types": excludedTypes,
	})
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "Go discovery:", err)
		os.Exit(1)
	}
}
