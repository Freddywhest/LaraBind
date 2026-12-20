// Package binding defines the scalar boundary used by generated Go imports.
package binding

// Scalar contains a LaraBind ABI tag and its corresponding Go value.
// Callers of generated APIs pass ordinary typed arguments.
type Scalar struct {
	Tag  uint32
	Data any
}

// Invoker dispatches through a live, in-process LaraBind runtime context.
type Invoker interface {
	Invoke(id uint64, args []Scalar) (Scalar, error)
}

type Failure struct {
	Status                  uint32
	Language, Code, Message string
}

func (e *Failure) Error() string { return e.Message }
