package argus

import (
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/config"
	"github.com/yantandeta0791/argus/internal/gateway"
	"github.com/yantandeta0791/argus/internal/spend"
)

type SecurityGateway = gateway.SecurityGateway
type Session = gateway.Session
type CallHandle = gateway.CallHandle
type Denied = gateway.Denied
type Config = config.Config
type Tracker = spend.Tracker
type Socket = audit.Socket
type Event = audit.Event
type Sink = audit.Sink

var New = gateway.New
var Load = config.Load
var OpenAudit = audit.Open
var ErrAuditUnavailable = audit.ErrAuditUnavailable
var ErrAbort = spend.ErrAbort
var ErrInjection = gateway.ErrInjection
var ErrHandle = gateway.ErrHandle
