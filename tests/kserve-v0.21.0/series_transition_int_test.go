package llmisvc_test

// Runs inside KServe v0.21.0's envtest suite. See README.md in this directory.
//
// envtest starts a kube-apiserver and etcd on the local machine. There are no
// nodes and no kubelet, so no pod runs: this shows what KServe's admission and
// controller do with the series' manifests, not whether a model is served.

import (
	"context"
	"os"
	"strings"
	"time"

	. "github.com/onsi/ginkgo/v2"
	. "github.com/onsi/gomega"
	appsv1 "k8s.io/api/apps/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/apis/meta/v1/unstructured"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/types"
	"k8s.io/client-go/util/retry"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/yaml"

	"github.com/kserve/kserve/pkg/apis/serving/v1alpha2"
	. "github.com/kserve/kserve/pkg/controller/v1alpha2/llmisvc/fixture"
)

const (
	seriesSvc   = "support-assistant"
	seriesStop  = "serving.kserve.io/stop"
	seriesQuiet = 8 * time.Second // how long "nothing changes" must hold
)

var _ = Describe("Series manifests", func() {
	BeforeEach(func() {
		if os.Getenv("SERIES_PART6") == "" || os.Getenv("SERIES_PART7") == "" {
			Skip("SERIES_PART6 and SERIES_PART7 are not set")
		}
	})

	// Manifests stay untyped, as kubectl sends them.
	manifest := func(env, ns string) *unstructured.Unstructured {
		raw, err := os.ReadFile(os.Getenv(env))
		Expect(err).ToNot(HaveOccurred())
		u := &unstructured.Unstructured{}
		Expect(yaml.Unmarshal(raw, &u.Object)).To(Succeed())
		u.SetNamespace(ns)
		return u
	}
	withBehavior := func(u *unstructured.Unstructured, name ...string) *unstructured.Unstructured {
		for _, path := range [][]string{{"spec", "scaling", "keda"}, {"spec", "prefill", "scaling", "keda"}} {
			hpa := map[string]any{"behavior": map[string]any{"scaleUp": map[string]any{"stabilizationWindowSeconds": int64(300)}}}
			if len(name) == 1 {
				hpa["name"] = name[0]
			}
			field := append(append([]string{}, path...), "advanced")
			Expect(unstructured.SetNestedMap(u.Object, map[string]any{"horizontalPodAutoscalerConfig": hpa}, field...)).To(Succeed())
		}
		return u
	}
	update := func(ctx context.Context, ns string, change func(*unstructured.Unstructured)) {
		Expect(retry.RetryOnConflict(retry.DefaultRetry, func() error {
			cur := &unstructured.Unstructured{}
			cur.SetGroupVersionKind(v1alpha2.LLMInferenceServiceGVK)
			if err := envTest.Get(ctx, types.NamespacedName{Name: seriesSvc, Namespace: ns}, cur); err != nil {
				return err
			}
			change(cur)
			return envTest.Update(ctx, cur)
		})).To(Succeed())
	}
	setSpec := func(want *unstructured.Unstructured) func(*unstructured.Unstructured) {
		return func(cur *unstructured.Unstructured) {
			cur.Object["spec"] = runtime.DeepCopyJSONValue(want.Object["spec"])
		}
	}
	inlinePD := func(cur *unstructured.Unstructured) {
		Expect(unstructured.SetNestedMap(cur.Object, map[string]any{
			"apiVersion": "llm-d.ai/v1alpha1", "kind": "EndpointPickerConfig",
			"plugins": []any{
				map[string]any{"type": "prefill-filter"}, map[string]any{"type": "decode-filter"},
				map[string]any{"type": "max-score-picker"}, map[string]any{"type": "always-disagg-pd-decider"},
				map[string]any{"type": "disagg-profile-handler", "parameters": map[string]any{"deciders": map[string]any{"prefill": "always-disagg-pd-decider"}}},
			},
			"schedulingProfiles": []any{
				map[string]any{"name": "prefill", "plugins": []any{map[string]any{"pluginRef": "prefill-filter"}, map[string]any{"pluginRef": "max-score-picker"}}},
				map[string]any{"name": "decode", "plugins": []any{map[string]any{"pluginRef": "decode-filter"}, map[string]any{"pluginRef": "max-score-picker"}}},
			},
		}, "spec", "router", "scheduler", "config", "inline")).To(Succeed())
	}

	// What the controller has produced, as one comparable value.
	type state struct{ MainRole, PrefillRole, Handler, Profiles string }
	observe := func(ctx context.Context, ns string) state {
		role := func(name string) string {
			d := &appsv1.Deployment{}
			if err := envTest.Get(ctx, types.NamespacedName{Name: name, Namespace: ns}, d); err != nil {
				Expect(client.IgnoreNotFound(err)).To(Succeed())
				return "absent"
			}
			return d.Spec.Selector.MatchLabels["llm-d.ai/role"]
		}
		s := state{MainRole: role(seriesSvc + "-kserve"), PrefillRole: role(seriesSvc + "-kserve-prefill"), Handler: "absent"}
		d := &appsv1.Deployment{}
		if envTest.Get(ctx, types.NamespacedName{Name: seriesSvc + "-kserve-router-scheduler", Namespace: ns}, d) == nil {
			text, _ := getSchedulerConfigText(d)
			for _, h := range []string{"single-profile-handler", "disagg-profile-handler"} {
				if strings.Contains(text, h) {
					s.Handler = h
				}
			}
			s.Profiles = strings.Join(schedulerProfileNames(text), ",")
		}
		return s
	}
	reaches := func(ctx context.Context, ns string, want state) {
		GinkgoHelper()
		Eventually(func() state { return observe(ctx, ns) }).WithTimeout(30 * time.Second).Should(Equal(want))
	}
	stays := func(ctx context.Context, ns string, want state) {
		GinkgoHelper()
		Consistently(func() state { return observe(ctx, ns) }).WithTimeout(seriesQuiet).Should(Equal(want))
	}
	mainReason := func(ctx context.Context, ns string) string {
		s := &v1alpha2.LLMInferenceService{}
		Expect(envTest.Get(ctx, types.NamespacedName{Name: seriesSvc, Namespace: ns}, s)).To(Succeed())
		for _, c := range s.Status.Conditions {
			if c.Type == "MainWorkloadReady" {
				return c.Reason
			}
		}
		return ""
	}
	deleteMain := func(ctx context.Context, ns string) {
		Expect(envTest.Delete(ctx, &appsv1.Deployment{ObjectMeta: metav1.ObjectMeta{Name: seriesSvc + "-kserve", Namespace: ns}})).To(Succeed())
	}

	part6 := state{"both", "absent", "single-profile-handler", "default"}
	stopped := state{"absent", "absent", "absent", ""}
	stale := state{"decode", "prefill", "single-profile-handler", "default"}
	pd := state{"decode", "prefill", "disagg-profile-handler", "prefill,decode"}

	It("series: Part 7 as published is admitted and gets the P/D profiles on an empty namespace", func(ctx SpecContext) {
		ns := NewTestNamespace(ctx, envTest).Name
		Expect(envTest.Create(ctx, manifest("SERIES_PART7", ns))).To(Succeed())
		reaches(ctx, ns, pd)
	}, SpecTimeout(2*time.Minute))

	It("series: an HPA behavior block without name is rejected by the CRD rule", func(ctx SpecContext) {
		ns := NewTestNamespace(ctx, envTest).Name
		err := envTest.Create(ctx, withBehavior(manifest("SERIES_PART7", ns)))
		Expect(err).To(MatchError(ContainSubstring("no such key: name")))
	}, SpecTimeout(time.Minute))

	It("series: an HPA behavior block with an empty name is admitted but never reconciled", func(ctx SpecContext) {
		ns := NewTestNamespace(ctx, envTest).Name
		Expect(envTest.Create(ctx, withBehavior(manifest("SERIES_PART7", ns), ""))).To(Succeed())
		stays(ctx, ns, stopped)
	}, SpecTimeout(2*time.Minute))

	It("series: Part 7 applied in place over Part 6 fails on the main Deployment's selector", func(ctx SpecContext) {
		ns := NewTestNamespace(ctx, envTest).Name
		Expect(envTest.Create(ctx, manifest("SERIES_PART6", ns))).To(Succeed())
		reaches(ctx, ns, part6)
		update(ctx, ns, setSpec(manifest("SERIES_PART7", ns)))
		Eventually(func() string { return mainReason(ctx, ns) }).WithTimeout(30 * time.Second).Should(Equal("ReconcileSingleNodeWorkloadError"))
		stays(ctx, ns, part6)
		update(ctx, ns, inlinePD)
		stays(ctx, ns, part6)
	}, SpecTimeout(3*time.Minute))

	It("series: deleting only the main Deployment leaves a stale router profile, which an inline config replaces", func(ctx SpecContext) {
		ns := NewTestNamespace(ctx, envTest).Name
		Expect(envTest.Create(ctx, manifest("SERIES_PART6", ns))).To(Succeed())
		reaches(ctx, ns, part6)
		update(ctx, ns, setSpec(manifest("SERIES_PART7", ns)))
		// Wait for the failure first, or the delete can race a reconcile of the old spec.
		Eventually(func() string { return mainReason(ctx, ns) }).WithTimeout(30 * time.Second).Should(Equal("ReconcileSingleNodeWorkloadError"))
		deleteMain(ctx, ns)
		reaches(ctx, ns, stale)
		stays(ctx, ns, stale)
		update(ctx, ns, inlinePD)
		reaches(ctx, ns, pd)
	}, SpecTimeout(3*time.Minute))

	It("series: stop, apply, start gives the P/D profiles", func(ctx SpecContext) {
		ns := NewTestNamespace(ctx, envTest).Name
		Expect(envTest.Create(ctx, manifest("SERIES_PART6", ns))).To(Succeed())
		reaches(ctx, ns, part6)
		update(ctx, ns, func(cur *unstructured.Unstructured) { cur.SetAnnotations(map[string]string{seriesStop: "true"}) })
		reaches(ctx, ns, stopped)
		update(ctx, ns, setSpec(manifest("SERIES_PART7", ns)))
		stays(ctx, ns, stopped)
		update(ctx, ns, func(cur *unstructured.Unstructured) { cur.SetAnnotations(nil) })
		reaches(ctx, ns, pd)
	}, SpecTimeout(3*time.Minute))
})
