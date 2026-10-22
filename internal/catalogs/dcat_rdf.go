package catalogs

// This deliberately bounded RDF/XML subset reads typed/Description nodes,
// resource/nodeID references, literal properties and parseType=Resource. It does
// not run an RDF reasoner, fetch a schema/context/entity, or implement RDF lists,
// XML literals, reification or arbitrary RDF/XML grammar. Unsupported syntax is
// an observable parse failure, never partially published metadata.
import (
	"bytes"
	"encoding/xml"
	"errors"
	"io"
	"net/url"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

const (
	rdfNS   = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
	dcatNS  = "http://www.w3.org/ns/dcat#"
	dctNS   = "http://purl.org/dc/terms/"
	foafNS  = "http://xmlns.com/foaf/0.1/"
	hydraNS = "http://www.w3.org/ns/hydra/core#"
	xmlNS   = "http://www.w3.org/XML/1998/namespace"
)

type rdfElement struct {
	name       xml.Name
	attrs      map[xml.Name]string
	text       []byte
	children   []*rdfElement
	base, lang string
}

type rdfValue struct {
	value, lang string
	resource    bool
}
type rdfNode struct {
	id         string
	properties map[string][]rdfValue
}
type rdfGraph struct {
	nodes          map[string]*rdfNode
	order          []string
	blank, triples int
}

var rdfName = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_.-]{0,199}$`)

func rdfIRI(base, ref string) (string, error) {
	u, err := url.Parse(ref)
	if err != nil || len(ref) > 4096 || strings.ContainsAny(ref, "\r\n\t ") {
		return "", errors.New("invalid RDF IRI")
	}
	b, err := url.Parse(base)
	if err != nil {
		return "", err
	}
	u = b.ResolveReference(u)
	if !u.IsAbs() || u.User != nil || len(u.String()) > 4096 {
		return "", errors.New("invalid RDF absolute IRI")
	}
	return u.String(), nil
}

func readRDFXML(data []byte, base string) (*rdfElement, error) {
	if len(data) > 8<<20 {
		return nil, errors.New("RDF metadata exceeds parser limit")
	}
	d := xml.NewDecoder(bytes.NewReader(bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf})))
	var root *rdfElement
	stack := []*rdfElement{}
	tokens, elements := 0, 0
	for {
		t, err := d.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, err
		}
		tokens++
		if tokens > 200000 {
			return nil, errors.New("RDF token limit exceeded")
		}
		switch v := t.(type) {
		case xml.StartElement:
			elements++
			if len(stack) >= 32 || elements > 50000 || len(v.Attr) > 100 {
				return nil, errors.New("RDF XML complexity exceeds limit")
			}
			n := &rdfElement{name: v.Name, attrs: map[xml.Name]string{}, base: base}
			if len(stack) > 0 {
				parent := stack[len(stack)-1]
				n.base, n.lang = parent.base, parent.lang
				parent.children = append(parent.children, n)
			} else if root != nil {
				return nil, errors.New("multiple RDF XML roots")
			} else {
				root = n
			}
			for _, a := range v.Attr {
				if _, exists := n.attrs[a.Name]; exists {
					return nil, errors.New("duplicate RDF XML attribute")
				}
				n.attrs[a.Name] = a.Value
			}
			if b, ok := n.attrs[xml.Name{Space: xmlNS, Local: "base"}]; ok {
				n.base, err = rdfIRI(n.base, b)
				if err != nil {
					return nil, err
				}
			}
			if lang, ok := n.attrs[xml.Name{Space: xmlNS, Local: "lang"}]; ok {
				n.lang = strings.ToLower(lang)
			}
			stack = append(stack, n)
		case xml.EndElement:
			if len(stack) == 0 {
				return nil, errors.New("unbalanced RDF XML")
			}
			stack = stack[:len(stack)-1]
		case xml.CharData:
			if len(stack) == 0 {
				if strings.TrimSpace(string(v)) != "" {
					return nil, errors.New("trailing RDF XML text")
				}
				continue
			}
			n := stack[len(stack)-1]
			if len(n.text)+len(v) > 65536 {
				return nil, errors.New("RDF literal exceeds limit")
			}
			n.text = append(n.text, v...)
		case xml.Directive:
			return nil, errors.New("RDF XML directives/entities are unsupported")
		case xml.ProcInst:
			if v.Target != "xml" || root != nil {
				return nil, errors.New("RDF XML processing instruction unsupported")
			}
		}
	}
	if root == nil || len(stack) != 0 {
		return nil, errors.New("missing or unclosed RDF XML root")
	}
	return root, nil
}

func rdfAttr(e *rdfElement, local string) (string, bool) {
	v, ok := e.attrs[xml.Name{Space: rdfNS, Local: local}]
	return v, ok
}
func rdfInheritedAttr(name xml.Name) bool {
	return name.Space == "xmlns" || name.Space == "" && name.Local == "xmlns" || name.Space == xmlNS && (name.Local == "base" || name.Local == "lang")
}
func (g *rdfGraph) node(id string) (*rdfNode, error) {
	if n := g.nodes[id]; n != nil {
		return n, nil
	}
	if len(g.nodes) >= 10000 {
		return nil, errors.New("RDF node capacity reached")
	}
	n := &rdfNode{id: id, properties: map[string][]rdfValue{}}
	g.nodes[id] = n
	g.order = append(g.order, id)
	return n, nil
}
func (g *rdfGraph) anonymous() string { g.blank++; return "_:generated:" + strconv.Itoa(g.blank) }
func (g *rdfGraph) add(n *rdfNode, predicate string, v rdfValue) error {
	g.triples++
	if g.triples > 30000 {
		return errors.New("RDF triple capacity reached")
	}
	n.properties[predicate] = append(n.properties[predicate], v)
	return nil
}
func (g *rdfGraph) subject(e *rdfElement) (string, error) {
	about, a := rdfAttr(e, "about")
	id, b := rdfAttr(e, "ID")
	node, c := rdfAttr(e, "nodeID")
	count := 0
	for _, ok := range []bool{a, b, c} {
		if ok {
			count++
		}
	}
	if count > 1 {
		return "", errors.New("conflicting RDF node identity")
	}
	if a {
		return rdfIRI(e.base, about)
	}
	if b {
		if !rdfName.MatchString(id) {
			return "", errors.New("invalid RDF ID")
		}
		return rdfIRI(e.base, "#"+id)
	}
	if c {
		if !rdfName.MatchString(node) {
			return "", errors.New("invalid RDF nodeID")
		}
		return "_:named:" + node, nil
	}
	return g.anonymous(), nil
}
func (g *rdfGraph) parseNode(e *rdfElement) (string, error) {
	if strings.TrimSpace(string(e.text)) != "" || e.name.Space == "" || e.name.Space == rdfNS && e.name.Local != "Description" {
		return "", errors.New("unsupported RDF node syntax")
	}
	id, err := g.subject(e)
	if err != nil {
		return "", err
	}
	n, err := g.node(id)
	if err != nil {
		return "", err
	}
	if e.name.Space != rdfNS {
		if err = g.add(n, rdfNS+"type", rdfValue{value: e.name.Space + e.name.Local, resource: true}); err != nil {
			return "", err
		}
	}
	for name, v := range e.attrs {
		if rdfInheritedAttr(name) || name.Space == rdfNS && (name.Local == "about" || name.Local == "ID" || name.Local == "nodeID") {
			continue
		}
		if name.Space == "" || name.Space == rdfNS || name.Space == xmlNS {
			return "", errors.New("unsupported RDF node attribute")
		}
		if err = g.add(n, name.Space+name.Local, rdfValue{value: v, lang: e.lang}); err != nil {
			return "", err
		}
	}
	if err = g.properties(n, e.children); err != nil {
		return "", err
	}
	return id, nil
}
func (g *rdfGraph) properties(n *rdfNode, children []*rdfElement) error {
	for _, p := range children {
		if p.name.Space == "" || p.name.Space == rdfNS && p.name.Local != "type" {
			return errors.New("unsupported RDF property name")
		}
		ref, r := rdfAttr(p, "resource")
		node, b := rdfAttr(p, "nodeID")
		parseType, pt := rdfAttr(p, "parseType")
		_, dt := rdfAttr(p, "datatype")
		count := 0
		for _, ok := range []bool{r, b, pt, dt} {
			if ok {
				count++
			}
		}
		if count > 1 {
			return errors.New("conflicting RDF property syntax")
		}
		for name := range p.attrs {
			if rdfInheritedAttr(name) || name.Space == rdfNS && (name.Local == "resource" || name.Local == "nodeID" || name.Local == "parseType" || name.Local == "datatype") {
				continue
			}
			return errors.New("unsupported RDF property attribute")
		}
		v := rdfValue{}
		switch {
		case r || b:
			if len(p.children) > 0 || strings.TrimSpace(string(p.text)) != "" {
				return errors.New("RDF reference contains content")
			}
			if r {
				var err error
				v.value, err = rdfIRI(p.base, ref)
				if err != nil {
					return err
				}
			} else {
				if !rdfName.MatchString(node) {
					return errors.New("invalid RDF reference nodeID")
				}
				v.value = "_:named:" + node
			}
			v.resource = true
		case pt:
			if parseType != "Resource" || strings.TrimSpace(string(p.text)) != "" {
				return errors.New("unsupported RDF parseType")
			}
			v.value, v.resource = g.anonymous(), true
			child, err := g.node(v.value)
			if err != nil {
				return err
			}
			if err = g.properties(child, p.children); err != nil {
				return err
			}
		case len(p.children) > 0:
			if dt || len(p.children) != 1 || strings.TrimSpace(string(p.text)) != "" {
				return errors.New("unsupported RDF property contents")
			}
			var err error
			v.value, err = g.parseNode(p.children[0])
			if err != nil {
				return err
			}
			v.resource = true
		default:
			v.value, v.lang = strings.TrimSpace(string(p.text)), p.lang
		}
		if err := g.add(n, p.name.Space+p.name.Local, v); err != nil {
			return err
		}
	}
	return nil
}

func parseRDFGraph(data []byte, base string) (*rdfGraph, error) {
	e, err := readRDFXML(data, base)
	if err != nil {
		return nil, err
	}
	g := &rdfGraph{nodes: map[string]*rdfNode{}}
	if e.name == (xml.Name{Space: rdfNS, Local: "RDF"}) {
		if strings.TrimSpace(string(e.text)) != "" {
			return nil, errors.New("non-node RDF root contents")
		}
		for name := range e.attrs {
			if !rdfInheritedAttr(name) {
				return nil, errors.New("unsupported RDF root attribute")
			}
		}
		for _, child := range e.children {
			if _, err = g.parseNode(child); err != nil {
				return nil, err
			}
		}
	} else if _, err = g.parseNode(e); err != nil {
		return nil, err
	}
	return g, nil
}

func rdfHasType(n *rdfNode, typ string) bool {
	for _, v := range n.properties[rdfNS+"type"] {
		if v.resource && v.value == typ {
			return true
		}
	}
	return false
}
func rdfLiteral(n *rdfNode, property string) string {
	values := []rdfValue{}
	for _, v := range n.properties[property] {
		if !v.resource && v.value != "" {
			values = append(values, v)
		}
	}
	// Prefer English then untagged metadata, with deterministic alternatives.
	priority := func(lang string) int {
		if lang == "en" || strings.HasPrefix(lang, "en-") {
			return 0
		}
		if lang == "" {
			return 1
		}
		return 2
	}
	sort.Slice(values, func(i, j int) bool {
		a, b := values[i], values[j]
		if priority(a.lang) != priority(b.lang) {
			return priority(a.lang) < priority(b.lang)
		}
		if a.lang != b.lang {
			return a.lang < b.lang
		}
		return a.value < b.value
	})
	if len(values) > 0 {
		return values[0].value
	}
	return ""
}
func rdfOne(n *rdfNode, property string, resourceOnly bool) string {
	values := map[string]bool{}
	for _, v := range n.properties[property] {
		if v.value != "" && (!resourceOnly || v.resource) {
			values[v.value] = true
		}
	}
	if len(values) != 1 {
		return ""
	}
	for v := range values {
		return v
	}
	return ""
}
func (g *rdfGraph) publisher(n *rdfNode) string {
	id := rdfOne(n, dctNS+"publisher", true)
	if p := g.nodes[id]; p != nil {
		return rdfLiteral(p, foafNS+"name")
	}
	return ""
}

func parseDCATRDF(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	g, err := parseRDFGraph(data, capture.SourceURL)
	if err != nil {
		return page, err
	}
	recognized := false
	for _, id := range g.order {
		n := g.nodes[id]
		if rdfHasType(n, dcatNS+"Catalog") {
			recognized = true
			for _, v := range n.properties[dcatNS+"catalog"] {
				if v.resource && !strings.HasPrefix(v.value, "_:") {
					link(&page, capture, v.value, "dcat-rdf", "catalog")
				}
			}
			for _, v := range n.properties[dcatNS+"dataset"] {
				if v.resource && g.nodes[v.value] == nil {
					link(&page, capture, v.value, "dcat-rdf", "dataset")
				}
			}
		}
		if rdfHasType(n, dcatNS+"Dataset") {
			recognized = true
			datasetID := rdfOne(n, dctNS+"identifier", false)
			if datasetID == "" && !strings.HasPrefix(id, "_:") {
				datasetID = id
			}
			title := rdfLiteral(n, dctNS+"title")
			landing := rdfOne(n, dcatNS+"landingPage", true)
			license := rdfOne(n, dctNS+"license", false)
			datasetRoot := root
			if publisher := g.publisher(n); publisher != "" && len([]rune(publisher)) <= 300 {
				datasetRoot.Publisher = publisher
			}
			distributions := n.properties[dcatNS+"distribution"]
			if len(distributions) == 0 {
				add(&page, datasetRoot, capture, mission, datasetID, title, landing, "", license)
			}
			for _, ref := range distributions {
				if !ref.resource {
					return page, errors.New("DCAT distribution must be a resource")
				}
				d := g.nodes[ref.value]
				if d == nil {
					add(&page, datasetRoot, capture, mission, datasetID, title, landing, "", license)
					continue
				}
				distLicense := license
				if len(d.properties[dctNS+"license"]) > 0 {
					distLicense = rdfOne(d, dctNS+"license", false)
				}
				access := landing
				if access == "" {
					access = rdfOne(d, dcatNS+"accessURL", true)
				}
				downloads := d.properties[dcatNS+"downloadURL"]
				if len(downloads) == 0 {
					add(&page, datasetRoot, capture, mission, datasetID, title, access, "", distLicense)
				}
				for _, download := range downloads {
					if !download.resource {
						return page, errors.New("DCAT downloadURL must be a resource")
					}
					before := len(page.Candidates)
					add(&page, datasetRoot, capture, mission, datasetID, title, access, download.value, distLicense)
					if len(page.Candidates) > before {
						ext := page.Candidates[len(page.Candidates)-1].Extensions
						ext["acquisition.distribution_title"] = rdfLiteral(d, dctNS+"title")
						ext["acquisition.distribution_format"] = rdfOne(d, dctNS+"format", false)
					}
				}
			}
		}
		// Hydra is a publisher-advertised view cursor, never a guessed page.
		for _, v := range n.properties[hydraNS+"next"] {
			if v.resource {
				link(&page, capture, v.value, "dcat-rdf", "next")
			}
		}
	}
	if !recognized {
		return page, errors.New("missing DCAT Catalog or Dataset type")
	}
	// Two distribution descriptions can name the same file with different
	// licenses. Generic ID deduplication must not hide contradictory rights.
	seen := map[string]Candidate{}
	for _, c := range page.Candidates {
		if prior, ok := seen[c.CandidateID]; ok && (prior.Publisher != c.Publisher || prior.Title != c.Title || prior.Extensions["acquisition.declared_license"] != c.Extensions["acquisition.declared_license"]) {
			return page, errors.New("conflicting DCAT candidate descriptions")
		}
		seen[c.CandidateID] = c
	}
	return page, nil
}
