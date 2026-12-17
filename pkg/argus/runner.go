package argus

import (
	"context"
	"errors"
)

// ToolRunner executes a host callback only after an audited authorization.
type ToolRunner struct{ Gateway *SecurityGateway }

func (r ToolRunner) Run(ctx context.Context, s Session, name string, input any, tool func(context.Context, any) (any, error)) (any, error) {
	h, err := r.Gateway.BeginCall(ctx, s, name, input)
	if err != nil {
		return nil, err
	}
	defer func() {
		if v := recover(); v != nil {
			_ = r.Gateway.FailCall(ctx, h, errors.New("tool panic"))
			panic(v)
		}
	}()
	output, err := tool(ctx, input)
	if err != nil {
		if failure := r.Gateway.FailCall(ctx, h, err); failure != nil {
			return nil, failure
		}
		return nil, errors.New("tool execution failed")
	}
	return r.Gateway.CompleteCall(ctx, h, output)
}
