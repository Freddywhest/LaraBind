package stream

import (
	"context"
	"errors"
	"larabind.local/go-adapter/binding"
)

// Consume keeps the handle on the invoking thread. Returning an error from
// visit stops demand and closes the producer before the caller resumes.
func Consume(ctx context.Context, call binding.Invoker, ids [3]uint64, args []binding.Scalar, bytes, items uint64, visit func([]byte) error) (err error) {
	if err = ctx.Err(); err != nil {
		return err
	}
	token, err := call.Invoke(ids[0], args)
	if err != nil {
		return err
	}
	id, ok := token.Data.(uint64)
	if token.Tag != 6 || !ok || id == 0 {
		return errors.New("invalid stream token")
	}
	defer func() {
		_, failure := call.Invoke(ids[2], []binding.Scalar{token})
		if err == nil {
			err = failure
		}
	}()
	for {
		if err = ctx.Err(); err != nil {
			return err
		}
		value, failure := call.Invoke(ids[1], []binding.Scalar{token})
		if failure != nil {
			return failure
		}
		if err = ctx.Err(); err != nil {
			return err
		}
		frame, ok := value.Data.([]byte)
		if !ok || value.Tag != 5 || len(frame) == 0 || len(frame) > 65537 {
			return ErrSize
		}
		if len(frame) == 1 && frame[0] == 0 {
			return nil
		}
		if frame[0] != 1 || items == 0 || uint64(len(frame)-1) > bytes {
			return ErrSize
		}
		items--
		bytes -= uint64(len(frame) - 1)
		if err = visit(frame[1:]); err != nil {
			return err
		}
	}
}
