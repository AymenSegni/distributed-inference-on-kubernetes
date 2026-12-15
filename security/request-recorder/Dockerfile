# request-recorder: TEST-ONLY backend for the CPU lab. Never deploy it with real traffic.
# Form: composed for DI-OPERATE-01. Validation status: built for linux/arm64 and run on the CPU lab, 15 December 2026.
# Base images pinned by index digest, looked up with `crane digest` on 14 December 2026.
FROM docker.io/library/golang:1.26.4-bookworm@sha256:b305420a68d0f229d91eb3b3ed9e519fcf2cf5461da4bef997bf927e8c0bfd2b AS build
WORKDIR /src
COPY go.mod ./
COPY cmd ./cmd
COPY internal ./internal
ENV CGO_ENABLED=0 GOFLAGS=-trimpath
RUN go test ./... && go build -ldflags='-s -w -buildid=' -o /out/request-recorder ./cmd/request-recorder

FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab
COPY --from=build /out/request-recorder /request-recorder
USER 65532:65532
EXPOSE 8000 8081
ENTRYPOINT ["/request-recorder"]
