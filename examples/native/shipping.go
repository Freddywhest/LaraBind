package shipping

import "errors"

func EstimateCents(region string) (int64, error) {
	if region == "" {
		return 0, errors.New("region required")
	}
	if region == "EU" {
		return 1200, nil
	}
	return 750, nil
}

//larabind:ignore
func InternalCarrierKey() string {
	return "redacted"
}
