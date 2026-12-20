package app

func Greeting(name string) string { return "Hello " + name }
func Block(data []byte) []byte { return data }
func Invert(data []byte) []byte {
    for i := range data { data[i] = ^data[i] }
    return data
}

type Entry struct {
    Name string
    Enabled bool
}

func EntryFields(name string, enabled bool) []string {
    model := Entry{Name: name, Enabled: enabled}
    if model.Enabled {
        return []string{model.Name, "true"}
    }
    return []string{model.Name, "false"}
}
