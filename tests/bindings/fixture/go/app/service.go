package app

func Add(left, right int64) int64  { return left + right }
func Ratio(value float64) float64  { return value / 2 }
func Echo(value []byte) []byte     { return value }
func Decorate(value string) string { return "go:" + value }
func Done()                        {}
func internal()                    {}
func ConfiguredOut()               {}

//larabind:ignore
func Ignored() {}

func Unsupported(value int) int { return value }

func Optional(value *int64) *int64 { return value }
func Reverse(values []int64) []int64 {
	for l, r := 0, len(values)-1; l < r; l, r = l+1, r-1 {
		values[l], values[r] = values[r], values[l]
	}
	return values
}

func TextList(values []string) []string { return values }

func MaybeText(value *string) *string { return value }

func TextMap(values map[string]string) map[string]string { return values }
