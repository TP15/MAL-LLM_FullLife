# Fake-provider answers for "Open reference as run"

Used only when the server runs with `MALC_LLM_PROVIDER=fake`: opening a reference model as a run approves
three gates, and every approval writes a StageDigest with a model call. These files are the offline answers
of those calls. They are a test device and say nothing about any model. With a real provider the
configured model writes the digests.
