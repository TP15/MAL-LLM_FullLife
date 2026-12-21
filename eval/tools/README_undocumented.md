# Fake-provider answers for B-DOC (reference language without user info)

Used only with `MALC_LLM_PROVIDER=fake`: B-DOC opens the reference language of L1–L3 with every `user info`
removed (D-085). Its stage-1 approval then asks the cheap model for a glossary of all elements and for a
StageDigest. These files are the offline answers of those two calls, one directory per case. The glossary
definitions are placeholders and say so; they are a test device and say nothing about any model. With a real
provider the configured cheap model writes the glossary. The same glossary answer is in `eval/cases/<case>/fixtures/dsl/glossary/1.json` for the re-approval
after the gate override (B-DOC-OVR). Built by `eval/tools/build_undocumented_fixtures.py`.
