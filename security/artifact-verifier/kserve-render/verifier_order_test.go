package llmisvc

// Runs inside KServe v0.21.0's own package tests (internal test, package
// llmisvc). See README.md next to this file.
//
// Provenance: composed for DI-OPERATE-01 (spec 5.2, "rendered workload contains
// verification in correct order for both roles"). It merges KServe's prefill
// and decode presets with the B1 manifest the way combineBaseRefsConfig does
// for a P/D service without workers (presets first, the service last), renders
// the preset variables, then calls the controller's own attachModelArtifacts
// for each role, which is the function that adds or skips the
// storage-initializer. No API server, no cluster, no GPU.
//
// What it proves at KServe v0.21.0 (d1482554fc4f66dd41aee70e01f5174e24f265bd):
//   - with storageInitializer.enabled=false, neither role gets a
//     storage-initializer, both keep fetch-and-verify as a regular init
//     container, and only fetch-and-verify can write the model volume, which
//     the main container mounts read-only at /mnt/models;
//   - with the initializer left on, KServe appends it AFTER fetch-and-verify in
//     both roles, so a verifier in the template would check an empty directory.
// What it does not prove: the order the kubelet runs them in (that is the
// Kubernetes init-container contract, sequential in list order), the Deployment
// the reconciler finally writes, or anything at runtime.

import (
	"context"
	"os"
	"path/filepath"
	"testing"

	corev1 "k8s.io/api/core/v1"
	"knative.dev/pkg/apis"
	"sigs.k8s.io/controller-runtime/pkg/client/fake"
	"sigs.k8s.io/yaml"

	"github.com/kserve/kserve/pkg/apis/serving/v1alpha2"
	"github.com/kserve/kserve/pkg/constants"
	"github.com/kserve/kserve/pkg/credentials"
	ktesting "github.com/kserve/kserve/pkg/testing"
	kserveTypes "github.com/kserve/kserve/pkg/types"
)

const verifierName = "fetch-and-verify"

func loadPreset(t *testing.T, name string) v1alpha2.LLMInferenceServiceSpec {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(ktesting.ProjectRoot(), "config", "llmisvcconfig", name))
	if err != nil {
		t.Fatal(err)
	}
	cfg := &v1alpha2.LLMInferenceServiceConfig{}
	if err := yaml.Unmarshal(raw, cfg); err != nil {
		t.Fatal(err)
	}
	return cfg.Spec
}

// renderRoles returns the decode and prefill pod specs after preset merge,
// variable rendering and attachModelArtifacts.
func renderRoles(t *testing.T, svc *v1alpha2.LLMInferenceService) (decode, prefill *corev1.PodSpec) {
	t.Helper()
	ctx := context.Background()
	merged, err := MergeSpecs(ctx,
		loadPreset(t, "config-llm-prefill-template.yaml"),
		loadPreset(t, "config-llm-decode-template.yaml"),
		svc.Spec)
	if err != nil {
		t.Fatal(err)
	}
	rendered, err := ReplaceVariables(svc, &v1alpha2.LLMInferenceServiceConfig{ObjectMeta: svc.ObjectMeta, Spec: merged}, &Config{})
	if err != nil {
		t.Fatal(err)
	}
	effective := svc.DeepCopy()
	effective.Spec = rendered.Spec

	r := &LLMISVCReconciler{Client: fake.NewClientBuilder().Build()}
	cfg := &Config{
		StorageConfig:    &kserveTypes.StorageInitializerConfig{Image: "kserve/storage-initializer:v0.21.0", CpuRequest: "100m", MemoryRequest: "100Mi", CpuLimit: "1", MemoryLimit: "1Gi"},
		CredentialConfig: &credentials.CredentialConfig{},
	}
	sa := &corev1.ServiceAccount{}
	sa.Name, sa.Namespace = "test", svc.Namespace
	decode = effective.Spec.Template.DeepCopy()
	prefill = effective.Spec.Prefill.Template.DeepCopy()
	for role, pod := range map[string]*corev1.PodSpec{"decode": decode, "prefill": prefill} {
		if err := r.attachModelArtifacts(ctx, sa, effective, corev1.PodSpec{}, pod, cfg, "main", constants.DefaultModelLocalMountPath, false); err != nil {
			t.Fatalf("%s: %v", role, err)
		}
	}
	return decode, prefill
}

func loadB1(t *testing.T) *v1alpha2.LLMInferenceService {
	t.Helper()
	path := os.Getenv("SERIES_PART9")
	if path == "" {
		t.Skip("SERIES_PART9 is not set")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	svc := &v1alpha2.LLMInferenceService{}
	if err := yaml.UnmarshalStrict(raw, svc); err != nil {
		t.Fatal(err)
	}
	return svc
}

func initIndex(pod *corev1.PodSpec, name string) int {
	for i, c := range pod.InitContainers {
		if c.Name == name {
			return i
		}
	}
	return -1
}

func names(pod *corev1.PodSpec) []string {
	out := []string{}
	for _, c := range pod.InitContainers {
		kind := "init"
		if c.RestartPolicy != nil && *c.RestartPolicy == corev1.ContainerRestartPolicyAlways {
			kind = "sidecar"
		}
		out = append(out, c.Name+"("+kind+")")
	}
	return out
}

func TestSeriesVerifierRunsAfterDownloadInBothRoles(t *testing.T) {
	svc := loadB1(t)
	decode, prefill := renderRoles(t, svc)
	for role, pod := range map[string]*corev1.PodSpec{"decode": decode, "prefill": prefill} {
		t.Run(role, func(t *testing.T) {
			t.Logf("init containers: %v", names(pod))
			if initIndex(pod, constants.StorageInitializerContainerName) >= 0 {
				t.Fatal("storage-initializer injected although storageInitializer.enabled=false")
			}
			i := initIndex(pod, verifierName)
			if i < 0 {
				t.Fatal("fetch-and-verify missing after merge")
			}
			if rp := pod.InitContainers[i].RestartPolicy; rp != nil {
				t.Fatalf("fetch-and-verify must be a regular init container, has restartPolicy %s", *rp)
			}
			var mainMount *corev1.VolumeMount
			for _, c := range append(append([]corev1.Container{}, pod.InitContainers...), pod.Containers...) {
				for _, m := range c.VolumeMounts {
					if m.Name != "verified-model" {
						continue
					}
					if !m.ReadOnly && c.Name != verifierName {
						t.Errorf("%s mounts the model volume writable", c.Name)
					}
					if c.Name == "main" {
						mm := m
						mainMount = &mm
					}
				}
				for _, m := range c.VolumeMounts {
					if m.MountPath == constants.DefaultModelLocalMountPath && m.Name != "verified-model" {
						t.Errorf("%s mounts %s from %s, not the verified volume", c.Name, m.MountPath, m.Name)
					}
				}
			}
			if mainMount == nil || mainMount.MountPath != "/mnt/models" || !mainMount.ReadOnly || mainMount.SubPath != "model" {
				t.Fatalf("main must mount the verified tree read-only at /mnt/models, got %+v", mainMount)
			}
		})
	}
}

func TestSeriesInitializerLeftOnRunsAfterVerifier(t *testing.T) {
	svc := loadB1(t)
	svc.Spec.StorageInitializer = nil
	uri, err := apis.ParseURL("hf://Qwen/Qwen3.6-27B-FP8:a56219b8202864dc6d3e565be5ff1eea01f54cb4")
	if err != nil {
		t.Fatal(err)
	}
	svc.Spec.Model.URI = *uri
	decode, prefill := renderRoles(t, svc)
	for role, pod := range map[string]*corev1.PodSpec{"decode": decode, "prefill": prefill} {
		t.Run(role, func(t *testing.T) {
			t.Logf("init containers: %v", names(pod))
			v, s := initIndex(pod, verifierName), initIndex(pod, constants.StorageInitializerContainerName)
			if v < 0 || s < 0 {
				t.Fatalf("want both containers, got %v", names(pod))
			}
			if s < v {
				t.Fatalf("storage-initializer (%d) before fetch-and-verify (%d): the article's ordering claim would be wrong", s, v)
			}
		})
	}
}
