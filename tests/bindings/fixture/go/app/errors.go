package app

import "errors"

func Checked(value int64) (int64, error) {
	if value < 0 {
		return 0, errors.New("private fixture data")
	}
	return value, nil
}

func Validate(flag bool) error {
	if !flag {
		return errors.New("private fixture data")
	}
	return nil
}
