# Changelog

## [0.3.0-rc.4](https://github.com/benchhand/benchhand-next/compare/rc/v0.3.0-rc.3...rc/v0.3.0-rc.4) (2026-12-12)


### Features

* **assembly:** hold rows in the assembly summary carry duration, fixture, orientation and cure (006 bhn-mol-592.3) ([#377](https://github.com/benchhand/benchhand-next/issues/377)) ([f5d600c](https://github.com/benchhand/benchhand-next/commit/f5d600c7625c0643ff482a954dbef1d6abbb5f9c))
* **assembly:** hold_short compares a hold with the cure time through record/units (006 bhn-6eef) ([#376](https://github.com/benchhand/benchhand-next/issues/376)) ([91a91c7](https://github.com/benchhand/benchhand-next/commit/91a91c7bb21ffaafdbc20883dedd2ef58e9a0694))
* **assembly:** place and retained_by rules (006 bhn-02o2) ([#380](https://github.com/benchhand/benchhand-next/issues/380)) ([e0fef89](https://github.com/benchhand/benchhand-next/commit/e0fef893ffa5a55d56f9cb94e77c49e0e4e8a95e))
* **assembly:** summary() rows of a hold carry duration, fixture, orientation and cure (006 bhn-mol-592.3) ([f5d600c](https://github.com/benchhand/benchhand-next/commit/f5d600c7625c0643ff482a954dbef1d6abbb5f9c))
* **assembly:** tool envelope rules and placements (006 bhn-osfn) ([#199](https://github.com/benchhand/benchhand-next/issues/199)) ([7fc329b](https://github.com/benchhand/benchhand-next/commit/7fc329b3ef7ceb5cddca6b096a7f85eae1c6879e))
* **assembly:** unit installation and existing equipment in steps (006 bhn-jv5p) ([#198](https://github.com/benchhand/benchhand-next/issues/198)) ([8fc098e](https://github.com/benchhand/benchhand-next/commit/8fc098e6eaf2a41cd136806d6675e3f3bddb3632))
* **contracts:** bundle-manifest accepts the prototype's null version binding ([#334](https://github.com/benchhand/benchhand-next/issues/334)) ([1de77ad](https://github.com/benchhand/benchhand-next/commit/1de77adfe035680afeef8929615c8c5ddb08a490))
* **contracts:** flow/activation 0.6.0 reapproval_scope activation model (spec 012 B1) ([#344](https://github.com/benchhand/benchhand-next/issues/344)) ([5986f7a](https://github.com/benchhand/benchhand-next/commit/5986f7a7ba2ecee6d338a35ac156c75438f3a921))
* **contracts:** flow/flow 0.5.0 TransitionRequest and approval scope, record/decision 2.1.0 ([#340](https://github.com/benchhand/benchhand-next/issues/340)) ([d02eed4](https://github.com/benchhand/benchhand-next/commit/d02eed4ee45812de6e0fc8f8089e83f3d175032b))
* **contracts:** record/assembly 1.4.0, torque_path.type gains weld, braze and solder ([629e71f](https://github.com/benchhand/benchhand-next/commit/629e71ff880d8f1f0ba7679c1a763a2f0db60c60))
* **contracts:** selection-assessment, recheck-stamp and change-impact record contracts (spec 013) ([#341](https://github.com/benchhand/benchhand-next/issues/341)) ([2cb1796](https://github.com/benchhand/benchhand-next/commit/2cb1796d7ade3167426d7cd32de8d7f98341398d))
* **contracts:** selection.assess, flow.impact, recheck.stamp and recheck.verify descriptors (spec 013 B7) ([#347](https://github.com/benchhand/benchhand-next/issues/347)) ([3738a08](https://github.com/benchhand/benchhand-next/commit/3738a0802549001df2f6cbf269afce31f5678bcd))
* **contracts:** torque_path accepts weld, braze and solder ([#333](https://github.com/benchhand/benchhand-next/issues/333)) ([629e71f](https://github.com/benchhand/benchhand-next/commit/629e71ff880d8f1f0ba7679c1a763a2f0db60c60))
* **contracts:** version.seal recovered lists the recovery steps it completed ([#321](https://github.com/benchhand/benchhand-next/issues/321)) ([b73e21a](https://github.com/benchhand/benchhand-next/commit/b73e21af31f033da90acfc1b6fbfbfe5f9810f6f))
* **contracts:** VersionPartsTool descriptor with its payload check (003 bhn-vyxa) ([#192](https://github.com/benchhand/benchhand-next/issues/192)) ([a6b26b8](https://github.com/benchhand/benchhand-next/commit/a6b26b80835242a0bb0e6b7c9b2766450751f3fa))
* **contracts:** VersionSealTool descriptor with its idempotency key (003 bhn-cgqc) ([#197](https://github.com/benchhand/benchhand-next/issues/197)) ([7456c0e](https://github.com/benchhand/benchhand-next/commit/7456c0e2a0432e238bb8ca63a4cd962720d7990e))
* **decisions:** a rewrite keeps the decision's id and number (012 bhn-pl62) ([#379](https://github.com/benchhand/benchhand-next/issues/379)) ([ea61590](https://github.com/benchhand/benchhand-next/commit/ea6159000e3de2aa087aa910da224a01ade67d96))
* **decisions:** interval, relaxation and policy citations (spec 012 B2) ([#357](https://github.com/benchhand/benchhand-next/issues/357)) ([1862924](https://github.com/benchhand/benchhand-next/commit/18629243b53c1eb755a5ae351b613189592b5ed6))
* **decisions:** refuse and report a gate decision for an undeclared transition (spec 012 AP-2) ([#363](https://github.com/benchhand/benchhand-next/issues/363)) ([5a2aa98](https://github.com/benchhand/benchhand-next/commit/5a2aa98c170ba8a88eb75387b62d518dceab82a1))
* **eval:** agent suite A01 to A13 with judge, relay and runner (spec 017 T010) ([#383](https://github.com/benchhand/benchhand-next/issues/383)) ([fea8114](https://github.com/benchhand/benchhand-next/commit/fea81149e56b4de67ac7a4ade3fee97447aca57e))
* **eval:** case bindings for every bindable inventory item (spec 017 T002) ([#374](https://github.com/benchhand/benchhand-next/issues/374)) ([f3ff75f](https://github.com/benchhand/benchhand-next/commit/f3ff75f7f01a4e9cec7cb4ad4f92a465c415eea7))
* **eval:** fuzz targets F1 tool arguments and F2 record files, with the corpus replay (spec 017 T004) ([#378](https://github.com/benchhand/benchhand-next/issues/378)) ([f6121c0](https://github.com/benchhand/benchhand-next/commit/f6121c0853b37d6f5db8a063f4c07eed6ef724e8))
* **eval:** the eval harness core, with oracles, crash classes and the installed-build runner (spec 017 T003) ([#371](https://github.com/benchhand/benchhand-next/issues/371)) ([7e039ac](https://github.com/benchhand/benchhand-next/commit/7e039ac87c296357aa1c2bb5004bb6aad011055c))
* **eval:** the eval inventory generator (spec 017 T001) ([#370](https://github.com/benchhand/benchhand-next/issues/370)) ([57b2e0f](https://github.com/benchhand/benchhand-next/commit/57b2e0fb085c0b2dd2405f2614044a2d7897dab7))
* **evidence:** concept, envelope and joint subjects for approved items (007 for 012 FR-048) ([#387](https://github.com/benchhand/benchhand-next/issues/387)) ([b865dc0](https://github.com/benchhand/benchhand-next/commit/b865dc0f89f8b0f471caf5a6853ed02bd7d25349))
* **evidence:** existing-part obligation rows and fingerprints (006 bhn-iabc) ([#191](https://github.com/benchhand/benchhand-next/issues/191)) ([9696402](https://github.com/benchhand/benchhand-next/commit/9696402c01e79986bb74d81cbc9b9fa74012461f))
* **evidence:** read the evidence inputs through a FileSource seam (spec 007 FR-047) ([#358](https://github.com/benchhand/benchhand-next/issues/358)) ([d733ed9](https://github.com/benchhand/benchhand-next/commit/d733ed9846c55efbfc669704b4b4cb4e984850a7))
* **flow:** decision request rules, approval requirement and user VOID (spec 012) ([#352](https://github.com/benchhand/benchhand-next/issues/352)) ([c543c43](https://github.com/benchhand/benchhand-next/commit/c543c430938918f478c94d04a2909e843d86ff58))
* **flow:** gate state and activations derived from the decision records ([#317](https://github.com/benchhand/benchhand-next/issues/317)) ([9548549](https://github.com/benchhand/benchhand-next/commit/954854954cb787ac7c62370e5a0974f981e1379c))
* **flow:** take a commitment's basis from its gate decision's approval scope (spec 001, 012 D6) ([#350](https://github.com/benchhand/benchhand-next/issues/350)) ([4681761](https://github.com/benchhand/benchhand-next/commit/4681761a2c9ffaf4324b2250d40051f4fe789f1b))
* **flow:** the provisional step of a staged gate (spec 012 AP-4) ([#373](https://github.com/benchhand/benchhand-next/issues/373)) ([40423b8](https://github.com/benchhand/benchhand-next/commit/40423b87317469e4af4c8e5950867faba41284db))
* **flow:** the write boundary regenerates the decision index in each decision write ([#320](https://github.com/benchhand/benchhand-next/issues/320)) ([d52700d](https://github.com/benchhand/benchhand-next/commit/d52700dc3198a47f2b165dcfe1accbc9f8653e3b))
* **flow:** update_decision retitles, changes status and renames a decision with link rewrite ([#316](https://github.com/benchhand/benchhand-next/issues/316)) ([c10a202](https://github.com/benchhand/benchhand-next/commit/c10a20212193a7ef676a30d8cae977c08becc425))
* **flow:** write gate decisions with their transition and evidence digest (spec 012 AP-1) ([#348](https://github.com/benchhand/benchhand-next/issues/348)) ([f1bc2f0](https://github.com/benchhand/benchhand-next/commit/f1bc2f0c83485d168fff50165a40f8c2f09088f1))
* **impact:** compare two versions over the domain fingerprints (spec 013 B4) ([#351](https://github.com/benchhand/benchhand-next/issues/351)) ([2cf7686](https://github.com/benchhand/benchhand-next/commit/2cf76866351b5e2533feb3487080309150e0e95d))
* **impact:** the two sides of a change-impact comparison (spec 013 B4) ([#345](https://github.com/benchhand/benchhand-next/issues/345)) ([9651cf9](https://github.com/benchhand/benchhand-next/commit/9651cf9cf3e98c3f68f59db850ca318cfa72369a))
* **impact:** what a change reopens (spec 013 B5) ([#356](https://github.com/benchhand/benchhand-next/issues/356)) ([77faa17](https://github.com/benchhand/benchhand-next/commit/77faa1740a7c443a02e0bf95a12ec4f32e31a432))
* **recheck:** git snapshot reads by object id (spec 013 B6) ([#346](https://github.com/benchhand/benchhand-next/issues/346)) ([e6fcbed](https://github.com/benchhand/benchhand-next/commit/e6fcbedcceb11cf752f5bb831b5fe3f72cfe9641))
* **recheck:** recheck.stamp writes the staged-gate stamp (spec 013 B6) ([#354](https://github.com/benchhand/benchhand-next/issues/354)) ([1118432](https://github.com/benchhand/benchhand-next/commit/111843267c6a9f8904df1211862cb9a498eaf049))
* **recheck:** the staged stamp pins the sealed hw/ versions (013 implement.4) ([#385](https://github.com/benchhand/benchhand-next/issues/385)) ([0dd692c](https://github.com/benchhand/benchhand-next/commit/0dd692c8b589831c77fc59b3ad6c07cdeaecb5f7))
* **recheck:** verify(mode) judges the stamp against the tree it reads (spec 013 B6) ([#364](https://github.com/benchhand/benchhand-next/issues/364)) ([6f1cf6e](https://github.com/benchhand/benchhand-next/commit/6f1cf6e42efacd40dac389fe3a116aebb73e9de5))
* **record:** declared interference for heat_set pairs (006 bhn-gh8m) ([#202](https://github.com/benchhand/benchhand-next/issues/202)) ([d4506f8](https://github.com/benchhand/benchhand-next/commit/d4506f8260dcceda34b261de46cfe00f6ba3b896))
* **record:** fidelity basis for part envelopes and named artifacts (005 bhn-uoc5) ([#190](https://github.com/benchhand/benchhand-next/issues/190)) ([a210452](https://github.com/benchhand/benchhand-next/commit/a210452cdcf41c4495f46ebc0edcf625cc6dd452))
* **record:** hold rules: cure_unsourced, and a non-positive hold time stays unknown (006 bhn-b120) ([#201](https://github.com/benchhand/benchhand-next/issues/201)) ([70d6c3c](https://github.com/benchhand/benchhand-next/commit/70d6c3c00b9102ee58a33842d592361ed3cc3f8f))
* **record:** select a calibration by precedence, with its basis ([#319](https://github.com/benchhand/benchhand-next/issues/319)) ([cf17059](https://github.com/benchhand/benchhand-next/commit/cf17059d78bd02e707469550c610cd06baabca69))
* **record:** stock coating on part and selection step (spec 013 IR-065) ([#353](https://github.com/benchhand/benchhand-next/issues/353)) ([581c857](https://github.com/benchhand/benchhand-next/commit/581c857e6890f041876648488509bdec26118abd))
* **record:** validate the assembly joint tree (006 bhn-z5nd) ([#188](https://github.com/benchhand/benchhand-next/issues/188)) ([dd9ec5e](https://github.com/benchhand/benchhand-next/commit/dd9ec5e0f8b2ed7d8870b89a4b58a8c1ee96ee02))
* **selection:** assess() composes the rules into the selection assessment (spec 013 B2) ([#362](https://github.com/benchhand/benchhand-next/issues/362)) ([3fb3235](https://github.com/benchhand/benchhand-next/commit/3fb323582aa60865e586e51208698e50107352c9))
* **selection:** input digest and currency fact for the recorded assessment ([#339](https://github.com/benchhand/benchhand-next/issues/339)) ([3dc240a](https://github.com/benchhand/benchhand-next/commit/3dc240a69b183c9d1743b3c10ff7fae2eb51c72f))
* **selection:** judge constraints, requirements and result identity (spec 013 B2) ([#349](https://github.com/benchhand/benchhand-next/issues/349)) ([fd27916](https://github.com/benchhand/benchhand-next/commit/fd279167d2b6bc2cbf56ee3ae4c5828798e77fcc))
* **selection:** optics, value quality, bounds, coverage and route families (spec 013 B2) ([#355](https://github.com/benchhand/benchhand-next/issues/355)) ([f5384dc](https://github.com/benchhand/benchhand-next/commit/f5384dc6efd7df1119dc89ce185282d1feace70a))
* **selection:** typed-record reader and the shared occurrence resolver (spec 013 B2) ([#342](https://github.com/benchhand/benchhand-next/issues/342)) ([bcbfaf0](https://github.com/benchhand/benchhand-next/commit/bcbfaf0df3b3faac4923a4a9704887ce97e2855c))
* **storage:** managed ignore and attribute files from the storage choice (003 bhn-lzm6) ([#189](https://github.com/benchhand/benchhand-next/issues/189)) ([ffc4427](https://github.com/benchhand/benchhand-next/commit/ffc4427848f8b35e8e19cca70dad199efb10eef5))
* **storage:** read the prototype hw/ record in place behind record-migration ([#322](https://github.com/benchhand/benchhand-next/issues/322)) ([7b3e637](https://github.com/benchhand/benchhand-next/commit/7b3e637290ca2818945676f716867607bdd1d612))
* **storage:** setup entry point records the main line and restores managed files (003 bhn-xqpt) ([#375](https://github.com/benchhand/benchhand-next/issues/375)) ([dd71aea](https://github.com/benchhand/benchhand-next/commit/dd71aea5d2db46c612ab4f4f314f262a79959424))


### Bug Fixes

* **assembly:** a unit-installing joining step with no facts is unknown, never passed (006 bhn-bzge.1) ([#382](https://github.com/benchhand/benchhand-next/issues/382)) ([120aea6](https://github.com/benchhand/benchhand-next/commit/120aea6b40a52d23c358f45888c5af0f2030bc83))
* **assembly:** a unit-installing joining step with no facts is unknown, not pass (006 bhn-bzge.1) ([120aea6](https://github.com/benchhand/benchhand-next/commit/120aea6b40a52d23c358f45888c5af0f2030bc83))
* **cel:** the expression-depth bound is the CEL parser's own limit of 32 ([#318](https://github.com/benchhand/benchhand-next/issues/318)) ([ac45e26](https://github.com/benchhand/benchhand-next/commit/ac45e264e9d5c65186dbac48c61ada307055e7d3))
* **contracts:** root_schema_id raises UnknownSchemaError for a pointer below a scalar ([#315](https://github.com/benchhand/benchhand-next/issues/315)) ([5a107fb](https://github.com/benchhand/benchhand-next/commit/5a107fb1a6962987046bc4e6dbb9a3236fffcad7))
* **evidence:** a mismatched bundle manifest hash credits nothing ([#336](https://github.com/benchhand/benchhand-next/issues/336)) ([a5dc078](https://github.com/benchhand/benchhand-next/commit/a5dc0781d566f825197767ecfa08edc045630498))
* **evidence:** freshness reads the cited file, not the sha the record names ([#338](https://github.com/benchhand/benchhand-next/issues/338)) ([feccc69](https://github.com/benchhand/benchhand-next/commit/feccc69c9e448a02fdd2cb2d5ab65d2f0f495474))
* **record:** refuse a reversed interval at the shared reader (005 bhn-mol-t0l.2) ([#203](https://github.com/benchhand/benchhand-next/issues/203)) ([5aeb227](https://github.com/benchhand/benchhand-next/commit/5aeb227e27b65661dd2d5fe5ae5e8715a59ad102))
* **record:** refuse a save that adds, changes or removes a migrated_gate trace (spec 012 B1) ([#343](https://github.com/benchhand/benchhand-next/issues/343)) ([e112a48](https://github.com/benchhand/benchhand-next/commit/e112a48aebc55af369a99a4bd5d9f27932aeabe9))
* **selection:** DIGEST_SCOPE covers placements, subassembly parents and model frames (013 implement.6) ([#384](https://github.com/benchhand/benchhand-next/issues/384)) ([5094da7](https://github.com/benchhand/benchhand-next/commit/5094da701063a7f19cf12af9d02f69a59a03a5ca))
* **selection:** DIGEST_SCOPE covers placements, subassembly parents and part model frames (013) ([5094da7](https://github.com/benchhand/benchhand-next/commit/5094da701063a7f19cf12af9d02f69a59a03a5ca))


### Refactors

* **evidence:** one canonical JSON digest for record evidence ([#331](https://github.com/benchhand/benchhand-next/issues/331)) ([29108c8](https://github.com/benchhand/benchhand-next/commit/29108c86119f008d72d9a60cbf19b0263a87db1b))
* **flow:** delete the legacy flow-state settler (security cut S26) ([#312](https://github.com/benchhand/benchhand-next/issues/312)) ([ce9331a](https://github.com/benchhand/benchhand-next/commit/ce9331a1ef19d9e92883da3433518010d9174207))
* **record:** merge evidence canonical_sha into fingerprints.digest ([29108c8](https://github.com/benchhand/benchhand-next/commit/29108c86119f008d72d9a60cbf19b0263a87db1b))
* **storage:** delete paths.py and limits.py, retire storage.max_path_bytes (S18) ([#372](https://github.com/benchhand/benchhand-next/issues/372)) ([f8c7d1f](https://github.com/benchhand/benchhand-next/commit/f8c7d1fe7f537d7a84f5a17e2e85b03ec52e7aaf))

## [0.3.0-rc.3](https://github.com/benchhand/benchhand-next/compare/rc/v0.3.0-rc.2...rc/v0.3.0-rc.3) (2026-12-10)


### Features

* **chain:** order findings through spec 008's builder, and refresh on cli only ([#303](https://github.com/benchhand/benchhand-next/issues/303)) ([02532f9](https://github.com/benchhand/benchhand-next/commit/02532f9b5fc8b7009c37523235780011416c2baf))
* **contracts:** common/finding 1.3.0 allows line and column beside host_path ([#276](https://github.com/benchhand/benchhand-next/issues/276)) ([64febe5](https://github.com/benchhand/benchhand-next/commit/64febe568f81145c7a27529840fc4ac34c7d7fc6))
* **contracts:** flow/gate-state 0.1.0 with GateState ([#266](https://github.com/benchhand/benchhand-next/issues/266)) ([0345cc4](https://github.com/benchhand/benchhand-next/commit/0345cc4208221a536fe7ce30bef6b881eca1dbd8))
* **contracts:** flow/guide 0.1.0 with GuideRequest and GuideTool ([#265](https://github.com/benchhand/benchhand-next/issues/265)) ([68e18d3](https://github.com/benchhand/benchhand-next/commit/68e18d3ea742676d4ba89b0a35398cca7c02fbcf))
* **contracts:** flow/guide GuidePayload, with a project and a no-project variant ([#267](https://github.com/benchhand/benchhand-next/issues/267)) ([21cec81](https://github.com/benchhand/benchhand-next/commit/21cec81c8976b8e933d76c3eda95c2bac8c461a6))
* **contracts:** jobs/tools 0.1.0 with the four jobs.* tool descriptors ([#261](https://github.com/benchhand/benchhand-next/issues/261)) ([9e7f47c](https://github.com/benchhand/benchhand-next/commit/9e7f47ccb398ab423756427c0108f6e78fa8f93e))
* **contracts:** the admin refusal names the provider admin command, carried by ToolDescriptor.cli_command ([#273](https://github.com/benchhand/benchhand-next/issues/273)) ([1e9182f](https://github.com/benchhand/benchhand-next/commit/1e9182fe08e235e0852b13ec1f41ced74dd4e9da))
* **contracts:** the drift gate fails a contract change without the right version bump ([#262](https://github.com/benchhand/benchhand-next/issues/262)) ([660d41f](https://github.com/benchhand/benchhand-next/commit/660d41f82798e1ed3441d0f7e87183fbb31d3b2d))
* **envelope:** a measurement finding carries its measured value and limit ([#278](https://github.com/benchhand/benchhand-next/issues/278)) ([0954e6b](https://github.com/benchhand/benchhand-next/commit/0954e6b0f4762d4088c5bf5a91c0019800e29d8d))
* **envelope:** a measurement finding fills the measured and limit quantities ([0954e6b](https://github.com/benchhand/benchhand-next/commit/0954e6b0f4762d4088c5bf5a91c0019800e29d8d))
* **envelope:** a measurement finding names its part, value with unit and limit ([#275](https://github.com/benchhand/benchhand-next/issues/275)) ([af5b129](https://github.com/benchhand/benchhand-next/commit/af5b129fd4efe2405d10b39a51d0d705c516edbe))
* **envelope:** read errors name their line; part findings name the parts, file and line ([#280](https://github.com/benchhand/benchhand-next/issues/280)) ([8dc68f4](https://github.com/benchhand/benchhand-next/commit/8dc68f4b946ca74c26494438a903fab62ef87fe7))
* **envelope:** the result envelope builder in core (008 bhn-9l9) ([#183](https://github.com/benchhand/benchhand-next/issues/183)) ([6fd59e5](https://github.com/benchhand/benchhand-next/commit/6fd59e5d2563981a2e271470ea1b5c304a258564))
* **flow:** legacy flow-state settler, not wired in yet (security cut S12) ([#257](https://github.com/benchhand/benchhand-next/issues/257)) ([156a19d](https://github.com/benchhand/benchhand-next/commit/156a19d40ba118bdf9f24bcebae7957c4fc18522))
* **guide:** a unit narrows the guide to its record item ([#282](https://github.com/benchhand/benchhand-next/issues/282)) ([81cc5a7](https://github.com/benchhand/benchhand-next/commit/81cc5a7984509c5dcc9ae24a12d490923171a1d8))
* **guide:** a unit narrows the guide to its record item's gates, findings and next actions ([81cc5a7](https://github.com/benchhand/benchhand-next/commit/81cc5a7984509c5dcc9ae24a12d490923171a1d8))
* **guide:** the analysis, critique, reconcile, design-freeze and release guides ([#272](https://github.com/benchhand/benchhand-next/issues/272)) ([357fb34](https://github.com/benchhand/benchhand-next/commit/357fb345e2166e0715a8216e95d1306bfa488c72))
* **guide:** the guide service returns a stage's steps, tools, gates and next actions ([#281](https://github.com/benchhand/benchhand-next/issues/281)) ([d73e3f6](https://github.com/benchhand/benchhand-next/commit/d73e3f6cd318a3c7664984749eb4c47255dea248))
* **guide:** the layout, parts, detail and bom guides ([#277](https://github.com/benchhand/benchhand-next/issues/277)) ([065d92c](https://github.com/benchhand/benchhand-next/commit/065d92c291dbcf7525e818eaf94fd78de68f225c))
* **guide:** the tools notes and the open-project guide ([#268](https://github.com/benchhand/benchhand-next/issues/268)) ([a7b1338](https://github.com/benchhand/benchhand-next/commit/a7b133889cbdaf84442cbe5165324f7035bdfeba))
* **jobs:** a pipes mode for SupervisedProcess ([#295](https://github.com/benchhand/benchhand-next/issues/295)) ([39e1ec4](https://github.com/benchhand/benchhand-next/commit/39e1ec4830edafaa1d3f64474d42c188c29e2d41))
* **jobs:** checkpoints over a stand-in store ([#286](https://github.com/benchhand/benchhand-next/issues/286)) ([4731ab6](https://github.com/benchhand/benchhand-next/commit/4731ab626d5d17f6354beeb8d1140941bf1cf90d))
* **jobs:** commit and confirm a start before the spawn; journal fallback and pruning ([#287](https://github.com/benchhand/benchhand-next/issues/287)) ([e062529](https://github.com/benchhand/benchhand-next/commit/e0625294d10a73062b5345e521d2e3f314c6c9bf))
* **jobs:** fail a job whose output is over the result cap; prune after each final write (spec 004 S5) ([#308](https://github.com/benchhand/benchhand-next/issues/308)) ([452ac0d](https://github.com/benchhand/benchhand-next/commit/452ac0d09c78378b7edc2a8e3ae127cfba045c7e))
* **jobs:** finalise a job at reap and keep its result with a digest ([#293](https://github.com/benchhand/benchhand-next/issues/293)) ([4572832](https://github.com/benchhand/benchhand-next/commit/45728321b5cdbca756359058d859a274f0b557a0))
* **jobs:** idempotency keys: key conflicts, the journal-off refusal and claim-holder judging ([#299](https://github.com/benchhand/benchhand-next/issues/299)) ([ae23933](https://github.com/benchhand/benchhand-next/commit/ae23933662ef8d1f231794c36b3c83fc752bbdbc))
* **jobs:** job_result serves the kept result by its fixed path (spec 004 B5) ([#307](https://github.com/benchhand/benchhand-next/issues/307)) ([6b2c567](https://github.com/benchhand/benchhand-next/commit/6b2c5671acf292cd2f4ae151648835fbf3b67d90))
* **jobs:** JobKinds registry and the own-tool kind refusal ([#297](https://github.com/benchhand/benchhand-next/issues/297)) ([5bd3536](https://github.com/benchhand/benchhand-next/commit/5bd3536aecff9b479031e40799e0d3caed6fdcd5))
* **jobs:** judge interrupted jobs at start and when asked; offer the re-run call ([#294](https://github.com/benchhand/benchhand-next/issues/294)) ([9ebab1d](https://github.com/benchhand/benchhand-next/commit/9ebab1db1a45af282bb24a044e95bf3721a7b2c2))
* **jobs:** refuse a start past max_running_jobs with jobs.too_many_running (spec 004 S5) ([#306](https://github.com/benchhand/benchhand-next/issues/306)) ([7e94ccd](https://github.com/benchhand/benchhand-next/commit/7e94ccd2fa92f9f63ca71f3cbedadb48706b462b))
* **jobs:** report the state database's reset findings in StartReport ([#300](https://github.com/benchhand/benchhand-next/issues/300)) ([74d320d](https://github.com/benchhand/benchhand-next/commit/74d320d31c2e047909fbb5adc923ed09147b486d))
* **jobs:** staging_state() and removal of stale staging folders at the service start ([#298](https://github.com/benchhand/benchhand-next/issues/298)) ([6df0ccd](https://github.com/benchhand/benchhand-next/commit/6df0ccd3ebb46909462e93f32da7745fd6186f7a))
* **jobs:** start_job, job_status and cancel_job as typed outcomes (spec 004 B5) ([#304](https://github.com/benchhand/benchhand-next/issues/304)) ([e4d04af](https://github.com/benchhand/benchhand-next/commit/e4d04afc74a968f536bd2e863adde571847103f6))
* **jobs:** the job journal opens through spec 003's state database ([#290](https://github.com/benchhand/benchhand-next/issues/290)) ([cb1cd62](https://github.com/benchhand/benchhand-next/commit/cb1cd62699db1a7bd4e4bc24498257ce685c8218))
* **jobs:** the job service keeps its records in the state database journal ([#279](https://github.com/benchhand/benchhand-next/issues/279)) ([41be281](https://github.com/benchhand/benchhand-next/commit/41be281bbf7cc65840f900d94fef2e95110d86dc))
* **jobs:** the ResultFinaliser protocol and the FinishedJob record ([#285](https://github.com/benchhand/benchhand-next/issues/285)) ([507c82c](https://github.com/benchhand/benchhand-next/commit/507c82c317e758c5455dce9aec45c0c6aae7639a))
* **jobs:** the service runs work through the JobWork protocol ([#289](https://github.com/benchhand/benchhand-next/issues/289)) ([2483495](https://github.com/benchhand/benchhand-next/commit/24834951672a447f53e19e8d46314c1e22e8a8eb))
* **middleware:** the chain re-derives order and guidance from the final findings ([#283](https://github.com/benchhand/benchhand-next/issues/283)) ([3495300](https://github.com/benchhand/benchhand-next/commit/34953009cd943a956776950b21f762232605b610))
* **middleware:** the chain's ResultFinaliser for finished jobs ([#288](https://github.com/benchhand/benchhand-next/issues/288)) ([9d400ee](https://github.com/benchhand/benchhand-next/commit/9d400eeb569c66443c1909642e4de51e59a9abf7))


### Bug Fixes

* 008 and 011 low review findings (order copy, publish errors and lock, redaction test) ([#296](https://github.com/benchhand/benchhand-next/issues/296)) ([7b1416a](https://github.com/benchhand/benchhand-next/commit/7b1416a85b1dedb8c05a48c55219f3e89bc4b343))
* **contracts:** a cyclic Python value is refused with the i-json rule instead of RecursionError ([#271](https://github.com/benchhand/benchhand-next/issues/271)) ([5c9346a](https://github.com/benchhand/benchhand-next/commit/5c9346a80d7fce23300596b169043d834502ed70))
* **contracts:** report removing an evaluating keyword under unevaluated* as breaking ([#259](https://github.com/benchhand/benchhand-next/issues/259)) ([d9e5158](https://github.com/benchhand/benchhand-next/commit/d9e51580b975a405146a0fa70ce2672d2f5d16e9))
* **deps:** update npm non-major ([dc0774c](https://github.com/benchhand/benchhand-next/commit/dc0774c06135a850889c292437044374f67f5e0c))
* **evidence:** a source name that isn't strict UTF-8 refuses instead of crashing assess() ([#269](https://github.com/benchhand/benchhand-next/issues/269)) ([e17b6fc](https://github.com/benchhand/benchhand-next/commit/e17b6fc45b99cd1f88fe16cef69cefe0e5fe4123))
* **jobs:** a job log is capped at its bound with one truncation line; result files stay raw user data ([#274](https://github.com/benchhand/benchhand-next/issues/274)) ([c932416](https://github.com/benchhand/benchhand-next/commit/c9324168828bd7d638a452423712565ad4767a3b))
* **release:** send the tag name with the draft notes edit, so the draft keeps its tag ([#247](https://github.com/benchhand/benchhand-next/issues/247)) ([811018c](https://github.com/benchhand/benchhand-next/commit/811018c906420ef1d1147e4ad0560016722643bc))


### Refactors

* **audit:** plain daily audit with rotation and retention (security cut S15) ([#251](https://github.com/benchhand/benchhand-next/issues/251)) ([440223f](https://github.com/benchhand/benchhand-next/commit/440223f76f558fa0f043d003af54eb8cbac99e7c))
* **cel:** CEL limits become fixed constants; cel/settings 0.3.0 (security cut S25) ([#253](https://github.com/benchhand/benchhand-next/issues/253)) ([2606c51](https://github.com/benchhand/benchhand-next/commit/2606c512ec9cb7470c96c1de5e257b7c683919f5))
* **env:** doctor and setup limits become fixed constants; config/benchhand 0.12.0 (security cut S24) ([#255](https://github.com/benchhand/benchhand-next/issues/255)) ([72e4c3e](https://github.com/benchhand/benchhand-next/commit/72e4c3e55a03609fe8fd99600538d96b8bdb7f2c))
* **env:** setup plan digest over the resolved root path (security cut S21) ([#249](https://github.com/benchhand/benchhand-next/issues/249)) ([57a003f](https://github.com/benchhand/benchhand-next/commit/57a003ff869cd15451eb992ecc3ca4345e1fdf61))
* **findings:** findings quote capped scalars only; record.url_credentials removed (security cut S19) ([#256](https://github.com/benchhand/benchhand-next/issues/256)) ([7f247bd](https://github.com/benchhand/benchhand-next/commit/7f247bd38a37fba6c58a6ff54ac6135827ee6e0a))
* **flow:** flow limits become fixed constants; config/benchhand 0.13.0 (security cut S23) ([#270](https://github.com/benchhand/benchhand-next/issues/270)) ([2973163](https://github.com/benchhand/benchhand-next/commit/2973163aca33bad72e78f074f2fce3a0607e97f7))
* **flow:** the flow write is one record transaction, with the legacy settler wired in (security cut S13) ([#263](https://github.com/benchhand/benchhand-next/issues/263)) ([a7c0061](https://github.com/benchhand/benchhand-next/commit/a7c0061b5190246650ab3904315ba8ce914d6e20))
* **jobs:** each start carries its call's finaliser; KeepOutput removed (spec 004 B5) ([#309](https://github.com/benchhand/benchhand-next/issues/309)) ([44335ce](https://github.com/benchhand/benchhand-next/commit/44335ce882ea20f37395833713eb074239d62827))
* **provider:** remove provider trust; a pinned manifest loads as its path (security cut S20) ([#252](https://github.com/benchhand/benchhand-next/issues/252)) ([b7d9d5f](https://github.com/benchhand/benchhand-next/commit/b7d9d5f618dac0f76fe71a21ad33c0ca89de5b6d))
* **record:** assembly occurrence, subassembly, step and retained-id limits retired (security cut S22) ([#248](https://github.com/benchhand/benchhand-next/issues/248)) ([32e1496](https://github.com/benchhand/benchhand-next/commit/32e149640e45173800cca6ef5111aacead8521da))
* **record:** evidence read once, anchor on frozen records only, bounded git observation (security cut S16) ([#243](https://github.com/benchhand/benchhand-next/issues/243)) ([d8c08b7](https://github.com/benchhand/benchhand-next/commit/d8c08b7744b4a43bd8afc3e1117a8789a125f98a))
* **record:** journal /2 with after-states, rename commit point, conflict-safe recovery (security cut S11) ([#250](https://github.com/benchhand/benchhand-next/issues/250)) ([7a7ce69](https://github.com/benchhand/benchhand-next/commit/7a7ce69419750828b4580fb37669e214cf5143bd))
* **storage:** main line read through git, git optional, max_git_file_bytes retired (security cut S8) ([#245](https://github.com/benchhand/benchhand-next/issues/245)) ([a40e55d](https://github.com/benchhand/benchhand-next/commit/a40e55da6e60ef1789bbc18a3c9ba3a66a05e6dd))

## [0.3.0-rc.2](https://github.com/benchhand/benchhand-next/compare/rc/v0.3.0-rc.1...rc/v0.3.0-rc.2) (2026-12-07)


### Features

* **config:** providers.select narrows a project's providers by manifest name (009/010 bhn-fw0s) ([272a0ec](https://github.com/benchhand/benchhand-next/commit/272a0ec71a555d51f998acb37073523e750d84dd))
* **contracts:** provider/cli 0.1.0, the provider CLI mount's inputs and two descriptors (010 bhn-falo) ([c51e6b3](https://github.com/benchhand/benchhand-next/commit/c51e6b3cca7c3389add0838b599ae2bc53287f56))
* **storage:** kept and disposable state tables; reset only on confirmed corruption (security cut S7) ([#237](https://github.com/benchhand/benchhand-next/issues/237)) ([a131f8d](https://github.com/benchhand/benchhand-next/commit/a131f8d37917eb6c3dc62d2cc3f6540677bb2523))


### Bug Fixes

* **config:** one shared limit gate refuses unusable limit values (005 bhn-i5fi) ([#210](https://github.com/benchhand/benchhand-next/issues/210)) ([551db1c](https://github.com/benchhand/benchhand-next/commit/551db1c6d6e49bb3196d5d78f4810dc7f34f0f19))


### Refactors

* **config:** plain precedence, retired keys and fixed job caps (security cut S4) ([#228](https://github.com/benchhand/benchhand-next/issues/228)) ([1b1b33a](https://github.com/benchhand/benchhand-next/commit/1b1b33a24baf1e9a1fabdbd0d7aac80e0f5fa3de))
* **guide,config:** plain packaged reads, realpath provider dedupe (security cut S17) ([#240](https://github.com/benchhand/benchhand-next/issues/240)) ([67f4c30](https://github.com/benchhand/benchhand-next/commit/67f4c3009aa8a87aab8df98ba9cfec9ddb5f7128))
* **middleware:** plain root containment, no file identity, schema test in contracts (security cut S14) ([#241](https://github.com/benchhand/benchhand-next/issues/241)) ([a5a607a](https://github.com/benchhand/benchhand-next/commit/a5a607a222ab0c8bd0402bdee9fc9605535912aa))
* **record:** fixed read caps and one bounded YAML loader (security cut S9) ([#233](https://github.com/benchhand/benchhand-next/issues/233)) ([a382944](https://github.com/benchhand/benchhand-next/commit/a3829443abde7b55402c4b78a26f5a89480a04d2))
* **record:** writes through inside/read_regular/write_atomic, no folder identity (security cut S10) ([#242](https://github.com/benchhand/benchhand-next/issues/242)) ([c0fa73d](https://github.com/benchhand/benchhand-next/commit/c0fa73da3574e9abc96a17ade536097237b41174))
* **storage:** one project lock, atomic writes and lock-free coherent reads (security cut S5) ([#226](https://github.com/benchhand/benchhand-next/issues/226)) ([db51e62](https://github.com/benchhand/benchhand-next/commit/db51e62ce08822c8437b369189de37d179a3d1e2))
* **storage:** open the state DB by path, drop link, mode, owner and identity checks (security cut S6) ([#232](https://github.com/benchhand/benchhand-next/issues/232)) ([261f384](https://github.com/benchhand/benchhand-next/commit/261f384b76ac4f5ffc94ce046dfd9d96855415b6))

## Changelog
