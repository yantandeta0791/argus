FROM golang:1.27.3-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY cmd cmd
COPY internal internal
COPY pkg pkg
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /argus ./cmd/argus && mkdir /state
FROM scratch
COPY --from=build --chown=65532:65532 /state /tmp
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/
COPY --from=build --chown=65532:65532 /state /state
COPY --from=build /argus /argus
COPY argus.yaml /argus.yaml
USER 65532:65532
WORKDIR /state
ENTRYPOINT ["/argus"]
CMD ["serve","--config","/argus.yaml"]
