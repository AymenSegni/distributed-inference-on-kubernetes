# tenant-salt and the test-only fault-processor.
# Form: composed for DI-OPERATE-01. Validation status: built for linux/arm64 and
# run on the CPU lab, 15 December 2026. The first build failed because go test
# needs testdata/, which the build now copies (F60).
# Base images pinned by index digest, looked up with `crane digest` on 14 December 2026:
#   docker.io/library/golang:1.26.4-bookworm
#   gcr.io/distroless/static-debian12:nonroot
#
# Build:  docker build --target tenant-salt -t REGISTRY/tenant-salt:TAG .
#         docker build --target fault-processor -t REGISTRY/fault-processor:TAG .   (CPU lab only)
FROM docker.io/library/golang:1.26.4-bookworm@sha256:b305420a68d0f229d91eb3b3ed9e519fcf2cf5461da4bef997bf927e8c0bfd2b AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download && go mod verify
COPY cmd ./cmd
COPY internal ./internal
COPY testdata ./testdata
ENV CGO_ENABLED=0 GOFLAGS=-trimpath
RUN go test ./... \
 && go build -ldflags='-s -w -buildid=' -o /out/tenant-salt ./cmd/tenant-salt \
 && go build -ldflags='-s -w -buildid=' -o /out/fault-processor ./cmd/fault-processor

FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab AS fault-processor
COPY --from=build /out/fault-processor /fault-processor
USER 65532:65532
ENTRYPOINT ["/fault-processor"]

FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab AS tenant-salt
COPY --from=build /out/tenant-salt /tenant-salt
USER 65532:65532
EXPOSE 9000
ENTRYPOINT ["/tenant-salt"]
