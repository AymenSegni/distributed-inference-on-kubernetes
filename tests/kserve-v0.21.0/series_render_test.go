package llmisvc_test

// Runs inside KServe v0.21.0's unit tests. See README.md in this directory.
//
// Renders KServe's decode and prefill presets for the series' Part 7 manifest
// and variations of it, runs the rendered launch script under bash with stub
// `vllm` and `python3` commands, and checks the --kv-transfer-config arguments
// that reach `vllm serve`. No vLLM runs.

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	"sigs.k8s.io/yaml"

	"github.com/kserve/kserve/pkg/apis/serving/v1alpha2"
	"github.com/kserve/kserve/pkg/controller/v1alpha2/llmisvc"
	ktesting "github.com/kserve/kserve/pkg/testing"
)

func TestSeriesConnectorFlags(t *testing.T) {
	path := os.Getenv("SERIES_PART7")
	if path == "" {
		t.Skip("SERIES_PART7 is not set")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	additionalArgs := func(p *corev1.PodSpec) string {
		for _, e := range p.Containers[0].Env {
			if e.Name == "VLLM_ADDITIONAL_ARGS" {
				return e.Value
			}
		}
		return ""
	}
	stubs := func(t *testing.T, version string, nixl bool) string {
		dir, probe := t.TempDir(), 1
		if nixl {
			probe = 0
		}
		for name, body := range map[string]string{
			"vllm":    fmt.Sprintf("#!/bin/bash\n[ \"$1\" = --version ] && { echo %s; exit 0; }\nprintf 'ARG\\t%%s\\n' \"$@\"\n", version),
			"python3": fmt.Sprintf("#!/bin/sh\nexit %d\n", probe),
		} {
			if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o755); err != nil {
				t.Fatal(err)
			}
		}
		return dir
	}

	const multi, nixl, offload = "MultiConnector", "NixlConnector", "OffloadingConnector"
	type top struct{ decode, prefill bool } // which role sets kvCacheOffloading
	for _, c := range []struct {
		name            string
		ownFlag         bool
		offload         top
		version         string
		nixl            bool
		decode, prefill string // connector vLLM receives, "" for none
	}{
		{"as published", true, top{}, "0.26.0", true, multi, nixl},
		{"own flag and kvCacheOffloading on both roles", true, top{true, true}, "0.26.0", true, multi, nixl},
		{"no flag, NIXL importable", false, top{}, "0.26.0", true, nixl, nixl},
		{"no flag, NIXL missing", false, top{}, "0.26.0", false, "", ""},
		{"no flag, top-level kvCacheOffloading", false, top{true, false}, "0.26.0", true, offload, nixl},
		{"no flag, kvCacheOffloading on both roles", false, top{true, true}, "0.26.0", true, offload, offload},
		{"no flag, kvCacheOffloading on both roles, vLLM 0.21", false, top{true, true}, "0.21.0", true, nixl, nixl},
		{"no flag, kvCacheOffloading on both roles, vLLM 0.34", false, top{true, true}, "0.34.0", true, offload, offload},
	} {
		for role, want := range map[string]string{"decode": c.decode, "prefill": c.prefill} {
			t.Run(c.name+"/"+role, func(t *testing.T) {
				svc := &v1alpha2.LLMInferenceService{}
				if err := yaml.UnmarshalStrict(raw, svc); err != nil {
					t.Fatal(err)
				}
				tier := &v1alpha2.KVCacheOffloadingSpec{CPU: resource.MustParse("100Gi")}
				if c.offload.decode {
					svc.Spec.KVCacheOffloading = tier
				}
				if c.offload.prefill {
					svc.Spec.Prefill.KVCacheOffloading = tier
				}
				file := filepath.Join(ktesting.ProjectRoot(), "config", "llmisvcconfig", "config-llm-"+role+"-template.yaml")
				preset, err := os.ReadFile(file)
				if err != nil {
					t.Fatal(err)
				}
				got, err := llmisvc.ReplaceVariables(svc, loadConfig(t, preset, file), &llmisvc.Config{})
				if err != nil {
					t.Fatal(err)
				}
				pod, args := got.Spec.Template, additionalArgs(svc.Spec.Template)
				if role == "prefill" {
					pod, args = got.Spec.Prefill.Template, additionalArgs(svc.Spec.Prefill.Template)
				}
				if !c.ownFlag {
					args = "--max-model-len=131072"
				}
				cmd := exec.CommandContext(t.Context(), "bash", pod.Containers[0].Command[1:]...)
				cmd.Env = append(os.Environ(), "PATH="+stubs(t, c.version, c.nixl)+":"+os.Getenv("PATH"), "VLLM_ADDITIONAL_ARGS="+args)
				out, err := cmd.CombinedOutput()
				if err != nil {
					t.Fatalf("%v\n%s", err, out)
				}
				var flags []string
				lines := strings.Split(string(out), "\n")
				for i, line := range lines {
					if line == "ARG\t--kv-transfer-config" {
						flags = append(flags, strings.TrimPrefix(lines[i+1], "ARG\t"))
					}
				}
				if want == "" {
					if len(flags) != 0 {
						t.Fatalf("want no flag, got %v", flags)
					}
					return
				}
				if len(flags) != 1 || !strings.Contains(flags[0], `"kv_connector":"`+want+`"`) {
					t.Fatalf("want exactly one flag with %s, got %v", want, flags)
				}
				t.Log(flags[0])
			})
		}
	}
}
