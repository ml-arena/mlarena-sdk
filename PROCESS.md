# mlarena-sdk — Python SDK

**Purpose**: Python client (`mlarena-sdk`, import `mlarena`; version in `pyproject.toml`) and the `mlarena` command over the public backend REST routes (`/api/*`).

**Key features**:
- Bearer-token auth: an API key `mlk_<scope>_<lookup>_<secret>` (`user` or `author`), a course key `mlc_…` (one course's push), or, in a GitHub Actions job, the 15-minute `mlo_…` token of the OIDC exchange (no stored secret).
- One method per backend route, plus client-side compositions (`submit`, `status`, `tail_logs`, `resolve_runtime`, `download_dataset`, `download_replay`, `chat`, `check`, `create_challenge_for_class`, `use_example_challenge`, `start_from_example_course`) that add no endpoint.
- The `mlarena` command (`whoami`, `submit`, `challenge push`, `course push`, `course status`, `course export`): the same methods from a shell or a workflow.
- Reads the backend's names as served (snake_case `LeaderboardRow`, `RunResult`, the submission status block); keeps no status set or key map of its own.
- Deprecated Python names from before the challenge/submission rename still resolve (published client).

**Links**: [`../../ARCHITECTURE.md`](../../ARCHITECTURE.md) · [`../../backend/PROCESS.md`](../../backend/PROCESS.md) (route groups, schemas) · [`../../frontend/PROCESS.md`](../../frontend/PROCESS.md) (peer consumer) · [`../../CLAUDE.md`](../../CLAUDE.md) (parity rule) · parity gaps: "Parity gaps" below

## Parity rule

The rule is [`../../CLAUDE.md`](../../CLAUDE.md) "Frontend ↔ SDK parity rule": a route change updates `mlarena/client.py` and `frontend/src/services/*` in the same change, auth is the only divergence, and SDK ergonomics are client-side compositions of public routes. What is specific to this repository:

- **No admin operation**: neither the `AdminUser` routes nor the admin inputs of public routes. The latter live in the platform repository's admin client (`mlarena-admin/`, never published), a subclass of `MLArenaClient` that reuses its private helpers `_put_settings`, `_course_body`, `_json_call`, `_resolve_tag_names` and `_request`: renaming one of them breaks it.
- The method table below is how parity is checked; the backend's per-prefix view is [`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Route families".

## Versioning

- The version is `pyproject.toml`'s; the release notes are `README.md` (an "Unreleased" section on top, then one section per release), which is also the user-facing reference.
- A published client: a rename or a removal is a minor release of the 4.x line with its note, and an old Python name keeps working through the deprecated aliases below. A removed route answers 410 with the sentence naming its replacement, which `_failed` puts in the message.
- The console's install line asks for `mlarena-sdk>=SDK_MIN_VERSION` (`frontend/src/components/app/agent-sample.ts`, shown on `/docs`): the oldest release whose routes all still exist. Raise it when a route an older release calls is removed.

## Module map

| File | Role |
|---|---|
| `mlarena/__init__.py` | `connect(api_key=None, base_url="https://ml-arena.com", *, course_key=None, allow_insecure=False, scope="user", audience=None)` → `MLArenaClient` with the credential `ci_auth.resolve_credentials` picks; `__version__`, `make_bundle` |
| `mlarena/client.py` | `MLArenaClient`: every REST method and composition; `_handle_response` / `_failed` (error mapping); `_json_call`; the terms refusal (`_refuse_without_terms`); the aliases (`_RENAMED_METHODS`, `_LEGACY_KWARGS`, `_deprecated_alias`) at the bottom |
| `mlarena/ci_auth.py` | Credential resolution ("Credentials"), `check_transport` (refuses `http://` to a non-loopback host unless `allow_insecure`), `check_token_shape`, the OIDC exchange, `ci_context_headers`; the route paths named once (`OIDC_EXCHANGE_PATH`, `COURSE_KEY_WHOAMI_PATH`) |
| `mlarena/bundle.py` | `bundle_files`, `make_bundle`, `read_bundle`, `bundle_root`, and `extract_bundle` / `check_extract_target` for the course export ("Bundles") |
| `mlarena/cli.py` | `main(argv)` behind `[project.scripts] mlarena` ("The `mlarena` command") |
| `mlarena/local.py` | `eval_context(env_dir, challenge_id=None, client=None)`: the env's `eval_context` for a local test, a mirror of `workers/flex_v1/executor/main.py` with no endpoint; `record_render(env, out_dir)` → `LocalRender`: the executor's replay API with the render collector's rules (default caps 900 frames, 600 s of video), writing viewable files under `out_dir/replay/` |
| `mlarena/chat.py` | `ChatConversation` (`client.chat(cid)`): `say`, `reset`, `transcript`, `total_amount_eur`, a loop over the `/api/chat/*` methods |
| `mlarena/exercise.py` | What `check()` adds: `source_of(obj)` (a function's or class's dedented source, or the str) and `format_attempt` |
| `mlarena/metrics.py` | `format_metric(value, spec)`: a value as the console's `formatMetric` shows it (same units and scaling; `None` / NaN → "—"; an unknown format raises). Presentation only |
| `mlarena/exceptions.py` | The error classes ("Errors") |

## Methods ↔ routes

One method per route, by family; a method's docstring names its route (`Mirrors …`). When this table drifts from `client.py`, fix the code, not the table.

| Family (methods) | Backend routes | Frontend service |
|---|---|---|
| Account: `me`, `accept_terms`, `profile`, `update_profile`, `trusted_repositories` (+ add / remove), `user_profile`, `organization` | `/api/auth/current_user`, `/api/auth/terms/accept`, `/api/profile/*`, `/api/users/{username}`, `/api/organizations/{slug}` | `AuthContext.tsx`, `apiService.ts`, `usersApi.ts`, `organizationsApi.ts` |
| CI credentials: `connect()` in GitHub Actions, `course_key_whoami` | `POST /api/auth/oidc/github`, `GET /api/auth/course_key` | none (the auth axis) |
| Teams: `challenge_team`, `create_team` … `respond_to_invitation`, `link_datagouv_reuse` / `unlink_datagouv_reuse` | `/api/teams/*` | `teamsApi.ts` |
| Challenges (public reads): `challenges` (open challenges only), `challenge`, `challenge_by_slug`, `datasets`, `challenge_footprint`, `replays`, `replay`, `latest_replays`, `agent_runtimes`, `machines`, `list_tags` | `/api/challenges/*`, `/api/agent-runtimes`, `/api/machines`, `/api/challenge_tags/tags` | `apiService.ts`, `machinesApi.ts` |
| Workspace: `workspace()` (`creator_challenges`, `teacher_courses`: deprecated compositions of it), `staffed()` (the active rows without counters) | `/api/author/workspace`, `/api/author/staffed` | `authorApi.ts` |
| Challenge authoring: `creator_challenge`, `available_kinds`, `update_challenge`, `make_challenge_private`, `update_settings`, tags, env files (`list_env_files` … `check_env`), the update of the files (`env_update`, `wait_for_env_update`, `cancel_env_update`, `revert_env`, `env_revisions`), `push_challenge`, `import_challenge_from_github`, image and markdown, benchmark files and `run_benchmark` / `benchmark_status`, `config_fields`, `config_schema`, `export_config`, lifecycle (`start_challenge`, `stop_challenge`, `end_challenge`, `scoring_update`, `cancel_runs_in_flight`, `archive_challenge`, `unarchive_challenge`, `challenge_deletion`, `delete_challenge`), `agent_template`, `submission_layout`, the file scoring form (`scoring_form`, `set_scoring_form`, `generate_scoring_baseline`), datasets, `creator_runs`, `add_challenge_match`, `creator_submissions`, `private_evaluation`, `challenge_overview`, `challenge_deploy_failures`, `challenge_participants` (+ `_csv`), `clean_redeploy_submission`, `clean_redeploy_all`, `soft_delete_submission`, assistants and invitations | `/api/creator_challenge/*` | `creatorChallengeApi.ts`, `assistantsApi.ts` |
| Submissions: `create_submission`, `copyable_submissions`, files (`upload_submission_file`, `upload_submission_bundle`, `list_submission_files` … `delete_submission_file`), `deploy_submission`, `submission_deploy_status`, `add_match`, `set_agent_runtime`, `delete_submission`, `my_submissions`, `submission`, `update_submission` (`rename_submission`, `set_submission_visibility`), `submission_runs`, `submission_deploys` | `/api/submissions/*` | `submissionsApi.ts` |
| Boards: `leaderboard`, `global_ranking`, `user_global_rank` | `/api/leaderboard/challenge/{id}`, `/api/ranking/*` | `leaderboardApi.ts` |
| Chat: `chat_challenge` (+ `wait_for_chat_agent`), `open_chat_session`, `chat_session`, `send_chat_message`, `chat_action`, `close_chat_session`, `export_chat_session`; staff: `chat_admin`, `update_chat_settings`, `chat_sessions`, `void_chat_session`, `unvoid_chat_session`, `export_chat_evidence` | `/api/chat/*` | `chatApi.ts` |
| Exercises: `exercise_challenge`, `submit_exercise`, `exercise_attempt`, `exercise_attempts`; staff: `exercise_admin`, `exercise_definition`, `update_exercise_definition`, `exercise_self_test`, `self_test_exercises`, `exercise_list` | `/api/exercise/*` | `exerciseApi.ts` |
| Credits: `credits` (`hosting`, `participation`, `packs`), `credit_usage`, `buy_credits` | `/api/credits`, `/api/credits/usage`, `/api/credits/checkout` | `creditsApi.ts` |
| Course reading: `create_course`, `list_courses`, `enrollment_info`, `enroll_in_course`, `course_catalog`, `course`, `module_overview`, `lesson`, `mark_lesson_*`, `my_progress`, `download_module_asset`, `course_cover` | `/api/academic_courses/*` | `coursesApi.ts` |
| Course authoring: `teacher_course`, `update_course`, `set_course_cover`, modules (`list_course_modules`, `create_course_module`, `copy_module_into_course`, `list_copyable_modules`, `reorder_modules`, `get_module`, `update_module`, `delete_module`, module assets), `add_course_challenge`, `update_course_challenge`, `reorder_module_challenges`, lessons (`create_lesson` … `preview_lesson`), `course_progress`, `export_course_grades_csv`, `export_course_csv`, `remove_student`, life (`archive_course`, `unarchive_course`, `duplicate_course`, `unlist_course_example`, `course_deletion`, `delete_course`, `send_course_report`), assistants and invitations | `/api/teacher/*` | `coursesApi.ts`, `assistantsApi.ts` |
| Course as a folder: `push_course`, `import_course_from_github`, `export_course_to_dir`; GitHub: `course_github`, `set_course_repository`, `switch_course_edited_in`, `create_course_key`, `revoke_course_key`, `course_repository_runs` | `/api/teacher/courses/{slug}/bundle`, `…/import-github`, `/api/academic_courses/{slug}/bundle`, `/api/teacher/course/{id}/github*`, `…/keys*` | `coursesApi.ts`, `courseGithubApi.ts` |
| LMS links (LTI 1.3): `course_lti_links`, `retry_lti_grades` | `/api/teacher/course/{id}/lti-links`, `…/lti-links/{link_key}/grades/retry` | `ltiApi.ts` |
| Assistant invitation link: `assistant_invitation`, `accept_assistant_invitation` (a key of any scope) | `/api/author/assistant_invitations/{token}[/accept]` | `assistantsApi.ts` |
| Compositions, no endpoint: `submit`, `status`, `tail_logs`, `resolve_runtime`, `runtime_options`, `agent_runtime`, `download_dataset`, `download_replay`, `chat`, `check`, `create_challenge_for_class` (the New dialog's "Challenge for my class": `me`, `create_course`, `add_course_challenge`), `use_example_challenge` ("Use in my course"), `start_from_example_course` ("Start from this course"), `local.*`, the `mlarena` command | — | — |

### Parity gaps

Console-only (a route the console calls, no SDK method):
- **Sign-in and the account** (the auth axis): password sign-in, register (its mail is a reset link), the reset link, forgot-password, logout, the emoji captcha (`/api/auth/login`, `register`, `forgot-password`, `reset-password/{token}`, `logout`, `challenge`, `verify-human`), the Google / GitHub / SAML sign-in and the GitHub link (`/api/auth/login/*`, `saml/*`, `github/*`), and API-key management (`GET /api/auth/api_keys`, `POST …/{scope}/rotate`: `SessionOnlyUser`, 403 to a bearer caller, so a leaked `mlk_user_…` key cannot mint an `mlk_author_…` one). `me()` reads `current_user`; `accept_terms` is in both.
- The landing page's contact form (`POST /api/contact/`) and the maintenance banner's read (`GET /api/maintenance/status`; the SDK raises `MaintenanceError` on the gate's 503).
- The public overview markdown / miniature reads (`GET /api/challenge_asset/*`), and an organization's logo (`GET /api/organizations/{id}/logo`): a challenge's staff read the first two through `challenge_markdown` / `challenge_image`.
- `GET /api/author/workspace?scope=all` (`require_admin_session`): `workspace()` has no `scope`.
- The admin inputs of public routes (the admin-only config keys of `PUT …/challenge/{id}/settings`, `POST /api/creator_challenge/challenge` for an open challenge, `is_public: true` on `PUT …/challenge/{id}`, `POST /api/teacher/course/{id}/example`): the console and the platform repository's admin client (`mlarena-admin/`). `create_challenge`, `create_competition` and `list_course_as_example` raise `MLArenaError` naming the console (`_ADMIN_METHODS`), the keywords `TypeError`.
- The LTI protocol and Deep Linking picker (`/api/lti/login`, `/launch`, `/jwks`, `/launch-context`, `/api/lti/deep-linking/*`): the auth mechanism of a browser an LMS launched, as SAML is. The LTI platform registration (`/api/admin/lti/*`, `AdminUserOrKey`): the console and the admin client.
- Every `AdminUser` route (a signed-in admin session, never a key): machines, queues and grants, maintenance toggle, data quality, admin runs, tags, users, organizations, credit grants, machine prices, the env-runtime image list (`GET /api/docker-kernel-version/`), `DELETE /api/challenges/<id>`.

SDK-only (no console screen; the auth axis and the author's tooling):
- `POST /api/auth/oidc/github` (`mlarena.ci_auth`: a GitHub Actions job's OIDC token for a 15-minute `mlo_` token) and `GET /api/auth/course_key` (`course_key_whoami()`: which course a `mlc_` key pushes): CI credentials, which a browser session never holds.
- `GET /api/creator_challenge/config_schema.json` (`config_schema()`): the JSON Schema of `challenge.toml` for an editor or a CI check; the console builds its form from `GET …/config_fields` (`config_fields()`).

## Contracts

Payloads are returned as served (dicts under the backend's names; the shapes are the backend's Pydantic models, [`../../backend/PROCESS.md`](../../backend/PROCESS.md)). The SDK keeps no status set or key map of its own and parses only what a composition needs.

### Requests and responses

- **Payload keys are the backend's exactly** (request schemas are `extra="forbid"`). A method sends only the keywords passed; where `None` must reach the server as null (`update_settings(window_days=None)`, `update_course(end_date=None)`, `add_course_challenge(pass_threshold=None)`) an `_UNSET` sentinel tells "not passed" from "clear it".
- **Removed keywords raise `TypeError`** naming their replacement, never an alias: `engine_id`, and the six pre-4.0.0 score keywords (`metric`, `metric2`, `is_elo_score`, `metric_order`, `frontend_precision`, `metrics_schema` → `metrics`, `_refuses_removed_score_kwargs`).
- **Config** ([`../../modelmanager/PROCESS.md`](../../modelmanager/PROCESS.md) "Challenge config"): one flat document; each key is the column name = the `update_settings` keyword = the `challenge.toml` key (`config_fields()`). Two editors, `update_settings` and `challenge.toml` (applied all or nothing on an env-file write or a bundle push, errors naming lines); a file-owned key is a 400 from `update_settings`. The GPU keys, the env runtime image and the data feed keys are admin-only and not in the SDK.
- **Runtime and agent runtimes** ([`../../modelmanager/PROCESS.md`](../../modelmanager/PROCESS.md) "Machines and queues", "Challenges"): `update_settings` carries `machine_id`, the nine sizing keys and `number_of_agents`; a code challenge offers `agent_runtime_ids` with a `default_agent_runtime_id`. `submit(..., runtime="sklearn")` resolves a runtime's `name` client-side over `challenge()["runtime_options"]` (`resolve_runtime`; no route takes a name).
- **Score model** ([`../../modelmanager/PROCESS.md`](../../modelmanager/PROCESS.md) "Score model"): a challenge declares `metrics: [MetricSpec]` (+ `window_days`); `update_settings(metrics=…)` sends the whole list; the server validates, the SDK only formats (`format_metric`).

### Errors

- Every refusal goes through `_handle_response` (401 / 403 / 404) or `_failed` (other codes) and carries `status_code` and `body`. No API call ends on `requests.raise_for_status()` (pinned by `test_no_api_call_ends_on_raise_for_status`); the one exception is the presigned-storage fetch of `download_dataset`.
- Classes (`mlarena/exceptions.py`): `MLArenaError` → `AuthenticationError` (401) → `PermissionDeniedError` (403) → `EnrollmentRequiredError` (`reason: "enrollment_required"`, `course_id`); `NotFoundError` → `ChallengeNotFoundError`, `SubmissionNotFoundError`, `ChatSessionNotFoundError`, `ExerciseAttemptNotFoundError`; `CourseEditedOnGithubError` (409 with `edited_in: "github"`, `repository`); `MaintenanceError` (503 with `maintenance_mode: true`; any other 503 stays `MLArenaError`); `SubmissionError` → `WaitTimeoutError` (`body` = the last status).
- A refusal a program may act on names its cause in `body["reason"]` beside `error`. One maps to a class (`enrollment_required`); the others pass through, documented on `MLArenaError`: `terms_required` (403), `out_of_credits` (409: the owner has no credits; a staff member's new work), `on_hold` (409: a participant's chat or exercise call while the owner has no credits), `files_unreadable` (503). A deploy 409 over a quota or the participant's credits carries `deployment_limits`, `active_submission_limits` and `participant_credits`; an added match's over the credits, the same body.

### Submissions and runs

- **Status block.** Every reply carrying a submission's `status` carries `SubmissionStatusFields` (`status`, `phase`, `last_status_message`, `status_update_ts`, `is_uploadable`, `is_deployable`, `is_settled`). The SDK gates on the served flags: `tail_logs` stops on `is_settled`, `submit` deploys only when `is_deployable`.
- **The submission** is `SubmissionOut` with `viewer_role` (`owner` | `teammate` | `staff` | `public`): every reader reads it, its runs, deploys and files; only the owner writes. `tail_logs` reads the latest attempt's runs (`submission_runs(sid, deploy_id=latest_deploy["id"])`).
- **Runs** are the backend's `RunResult`: run columns plus one `RunSubmissionResult` per agent; the caller finds its own row by `submission_id`. Diagnostics the caller may not read are null (`env_*` on participant routes; `job_error_message` and `credits` for staff only; `my_credits` is the caller's own part, for a participant of an open challenge); a null footprint value means not metered, and so does a null `cpu_time_sec` or `gpu_busy_sec` of `credits`. `replays()` rows are the public `ReplayRun` (no metrics or diagnostics). `download_replay` names the file `<simulation_result_id>` + the format's suffix.
- **Added matches.** `add_match(cid, sid, opponent_ids)` (the owner, one deploy of the daily quota, a rated board whose `added_matches_enabled` is on) and `add_challenge_match(cid, submission_ids)` (the staff, any board, no quota) send the ids as given, in seat order, and leave every rule to the server (a value that is not a list of ids is the typed body's 400). `submission_deploy_status()["can_add_match"]` is the server's verdict, the quota aside; a run's `added_by` (`participant` | `staff` | None) is passed through. `add_match`'s quota 409 is a plain `{error}` sentence, without the deploy's `deployment_limits` block; the rules: [`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Added matches".
- **A submission's files.** A file's name is its `/`-separated path in the submission's folder, in every method: `agent.py`, `my_agent/policy.py`. `upload_submission_bundle` (`submit(folder=…)`) replaces the whole folder; `upload_submission_file` stores one file under its base name and makes no sub-folder. The two reads quote the path in the URL and keep its slashes; `download_submission_file` writes the file under its own name.
- **`submit` checks first.** It takes exactly one of `agent=`, `files=` and `folder=`, reads `challenge()` once and refuses before creating anything: a runtime outside `runtime_options`, an `agent=` that is not a class or a module (a class's source is the whole `agent.py`), a `folder=` that is no directory or has no `agent.py` at its root, `agent=` or `folder=` on a challenge whose entry file is not `agent.py`, a missing file, two files of one base name, more files or bytes than the challenge allows (a folder's are the ones `bundle_files` lists). The server still validates. An error after the create carries `MLArenaError.submission_id`, and before the deploy is accepted the message names the `deploy_submission` / `delete_submission` calls (`_left_behind`); nothing is deleted.
- **`submit` returns** `{"submission_id", "deploy"}`; `wait=True` returns an `active` submission or raises `SubmissionError` (`WaitTimeoutError` on its timeout); `deploy=False` stops after the upload check.
- **Same commit.** A submission created by an `mlo_` token records the run's commit (`source_revision`). A second create of the same commit is a 409 with `body["submission_id"]` unless `allow_same_commit=True`; `submit` turns that 409 alone into `{"submission_id", "deploy": None, "already_submitted": True, "status": …}`.

### Boards

- **`leaderboard(challenge_id, top=None, *, aggregate=None, me=False, q=None, window=None, offset=None, around=None, board=None)`** sends only the passed keys; without `aggregate` the server serves `user` (one row per participant), as the console asks, and without `board` the final board (the envelope's `board`).
- It returns the envelope's `leaders` as a DataFrame with every other key (`challenge`, `board`, `is_final_board_shown`, `total`, `me`, `around`, `matches`, `course_context`) on `df.attrs`, or the envelope dict without pandas. Each row's `metrics` becomes one column per declared key, its `private_metrics` one `private_metrics_<key>` column per key and, with a window, its `metrics_window` one `metrics_window_<key>` column per key (`_leaderboard_records`); `df.attrs["metrics"]` is the declaration; a declared key equal to a row column raises.
- **The private evaluation, for the staff.** `private_evaluation(challenge_id, all=True | submission_ids=[…])` queues one private run per submission and returns `{"queued", "refused"}` (a code per submission left out); `creator_submissions` serves each `private_score` and latest `private_run`. `update_challenge(challenge_id, is_final_board_shown=True)`, for the challenge's owner or an admin, makes the private board the final one once submissions are closed (409 `final_board_needs_end` before). `leaderboard(board="private")` is a `PermissionDeniedError` for a participant until then. The rules: [`../../backend/PROCESS.md`](../../backend/PROCESS.md) "The staff's views", "Leaderboard and ranking".
- A course challenge's board is its class. When `course_context["names_withheld"]` is true (a public course the caller is not a member of) the identifying columns are None and `q` / `around` are refused; a private course's board is its members' only (404). The SDK passes both through.

### Chat and exercise challenges

- **No upload, no deploy**: the team's submission is born `active` with its first chat session or attempt; `create_submission` answers 409.
- **Chat.** The agent sleeps after 30 idle minutes and a read of `chat_challenge` wakes it: `wait_for_chat_agent` polls that read until `agent_online`, and `chat().say()` calls it before `open_chat_session` (409 while offline). `send_chat_message(wait=True)` polls `chat_session` every 0.7 s until the turn is `completed` or `failed`; its timeout restarts whenever the served `queue_position` goes down. `open_chat_session(wait=True)` polls the same way when the 201 view's `turn` is in flight: a `start` turn, which a challenge whose manifest declares `hud` opens every conversation with (the session view's `hud`: what the env shows above the conversation after its last completed turn); without the wait, a message sent at once is a 409 `turn_in_flight`. `chat_action(wait=True)` (an action the `hud` offers, no message) polls the same way. Money is served as two-decimal strings; only `ChatConversation.total_amount_eur` parses a `Decimal`. `update_chat_settings` sends only the keywords passed (`llm_api_key=""` clears the key, which is never read back: `llm_api_key_set`).
- **Exercises.** `submit_exercise` sends both `code` and `answer` (exactly one non-null, checked before any request) and, with `wait=True`, polls `exercise_attempt` every 0.4 s until `passed` / `failed` (returned) or `error` (raised, the attempt in `.body`). `check()` sends `source_of(obj)` and prints `format_attempt`. The limits are config keys of `update_settings`.

### Courses

- **A challenge belongs to one course** ([`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Authoring (`/api/teacher`)"). `add_course_challenge(course_id, name=None, *, kernel_version=None, copy_from_challenge_id=None, module_id=None, pass_threshold=_UNSET, machine=None)` sends exactly one of `kernel_version` / `copy_from_challenge_id` (`TypeError` otherwise, and on an int in place of `name`). `machine` is required with `kernel_version` and refused with `copy_from_challenge_id` (`TypeError`, before any request); a name is resolved against `machines(kernel_version)` (`_machine_id`; `ValueError` for one not offered) and sent as `machine_id`. `create_challenge_for_class` requires `machine` for a build and resolves a name before it creates the course; `machine` with a copy is refused by `add_course_challenge`, after the course is created. `update_course_challenge(module_id, challenge_id, /, **fields)` takes `pass_threshold` and `module_id` as body keys; the positional `module_id` is the path. An open challenge is not created through the SDK.
- **One kind of author.** No account flag opens authoring: every staff member of a challenge writes its code and files. `can_copy` on a challenge reference is the copy routes' rule. An account is bounded by `max_courses_limit` and, at Start, the `started_challenges_cap` / `started_sets_cap` blockers; admins are exempt.
- **Terms** ([`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Auth", Terms of use). `accept_terms()` takes an `author` key (a `user` key or an `mlo_` token is a 403); `me()["terms_accepted_at_ts"]` reads it back. Until then the creating routes answer 403 `reason: "terms_required"`; `_handle_response` raises it as `PermissionDeniedError` with a message that adds the terms page and `client.accept_terms()` (under a CI credential: that the account's holder accepts). The SDK never accepts by itself. `create_challenge_for_class` and `use_example_challenge` into a new course read `me()` first (`_refuse_without_terms`) and raise the same error before creating the course; the one-route copies raise the route's refusal as it is. No CLI command creates a challenge.
- **Course as a folder** (the manifest is the server's: [`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Course bundle"; the client parses none of it). `export_course_to_dir(slug, path, *, overwrite=False)` unpacks `GET /api/academic_courses/{slug}/bundle` with `extract_bundle` and returns the parsed `course.yaml`. The target must be missing or empty (checked before the request); `overwrite=True` writes the course's files over a folder's and keeps the rest, so a checkout keeps its `.git`.
- **Course on GitHub** ([`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Course on GitHub"). `course_github()` is `CourseGithubOut` as served; `create_course_key` returns the token once. A write of a course in `github` mode is a 409 raised as `CourseEditedOnGithubError`. With a course key, `push_course` without `slug=` asks `course_key_whoami()` for its course, and inside GitHub Actions sends `ci_context_headers()` (`X-MLArena-CI-Repository`, `-Commit`, `-Ref`, `-Run-Url`, `-Actor`), recorded on the run row.
- **Payload names.** A course carries `has_cover`, never a stored path (the catalog is public, and an NFS path would publish the share's layout); the client builds the cover URL from the id (`course_cover`). A module object is keyed `id`, a course's module row `module_id`, a module's challenge row `challenge_id`. A lesson links a module asset by its path, resolved against `lesson()["asset_base_url"]`.

### Credentials

- **One order** for `connect()` and the CLI (`ci_auth.resolve_credentials`): `api_key` or `course_key` → `MLARENA_API_KEY` or `MLARENA_COURSE_KEY` (two of one level raise) → GitHub Actions OIDC when `ACTIONS_ID_TOKEN_REQUEST_URL` and `ACTIONS_ID_TOKEN_REQUEST_TOKEN` are set. A key that is set but malformed raises; it is never a reason to try the next source. None found raises, naming them.
- **Token shapes** (`check_token_shape`): `mlk_<scope>_<lookup>_<secret>`, a course key `mlc_<lookup>_<secret>`, an exchanged `mlo_<lookup>_<secret>`.
- **The exchange**: the Actions token for the audience (`audience` → `MLARENA_OIDC_AUDIENCE` → the base URL), then `POST /api/auth/oidc/github` `{token, scope}` → `{access_token, expires_at_ts, username, source_revision}`. A 401 / 403 raises with the server's message unchanged. The client renews the token 60 s before `expires_at_ts`, so a `submit(wait=True)` may outlive it.
- **Scopes asked**: `submit` and `whoami` ask `user`, `challenge push` `author` (`OIDC_SCOPES`); the `course` commands never exchange (`oidc=False`). `connect(scope="creator" | "teacher")` warns and asks for `author` (`LEGACY_OIDC_SCOPES`).

### Bundles

- `push_challenge` / `push_course` / `upload_submission_bundle` send one multipart field `archive`: `make_bundle(dir)` (a deterministic .zip rooted at the directory; `.git`, `__pycache__`, `*.pyc`, `.DS_Store`, `__MACOSX`, `._*`, `.venv`, `node_modules`, `.ipynb_checkpoints` left out; a symbolic link raises) or an existing `.zip` / `.tar.gz` as it is. The server extracts, validates and applies.
- `subpath` (CLI `--path`) is the folder holding the challenge or the course: for a directory both bundle only that folder; for an archive `push_challenge` sends it as the route's `path` query and `push_course` raises (the course route takes none).
- `extract_bundle(archive, directory, *, overwrite=False)` refuses any unsafe entry before writing (absolute path, backslash, `:`, `.` / `..` / empty component, link, duplicate, case-only clash, file-and-folder clash, more than `MAX_EXTRACT_FILES` or `MAX_EXTRACT_BYTES` declared), streams each entry into a staging folder held to its declared size, and moves the files into place only when all are written: a refusal writes nothing.
- A challenge push that answers 200 with `validation.ok` false applied a broken `env.py`: the CLI prints the errors and exits 1.

### The `mlarena` command

- `whoami`, `submit`, `challenge push`, `course push`, `course status`, `course export`: the same methods from a shell or a workflow (`mlarena/cli.py`, one `cmd_*` per command). Exit 0 / 1 (refused or failed) / 2 (usage).
- `_challenge_report_lines` / `_course_plan_lines` are the one place each bundle response's keys are read (a course plan: one line per changed item with its `changes`, every `warnings` sentence, the asset paths cut at `PLAN_PATHS_SHOWN`).
- Under `GITHUB_ACTIONS=true` it writes the job summary and `::error::` annotations, and `_set_outputs` appends `key=value` lines to `$GITHUB_OUTPUT`: `submit` → `submission-id`, `url`, `status`, `already-submitted`, `score`; `challenge push` → `url`, `env-changed`; `course push` → `url`, `course-slug`. The composite action `github/action/action.yml` maps them.
- `whoami` exits 1 when `me()["is_authenticated"]` is false (the route answers 200 to any bearer). `submit --wait` stops after `--timeout` (`DEFAULT_WAIT_TIMEOUT_SEC`, 1800) and exits 1.
- `submit --dir` is `submit(folder=…)` on a code challenge; on a file challenge it is the folder's one file, and a sub-folder is refused (exit 2) once the challenge is read. `--files` refuses a folder before any request.
- `submit` of a commit already submitted ("Same commit") writes the outputs and exits 0, unless it deploys (no `--no-deploy`) and the existing submission `is_settled` and is not `active`: then it exits 1 naming it, its status and its page.
- With `MLARENA_COURSE_KEY`, `course push` prints the key's course and mode, refuses a `--slug` of another course (exit 2), and prints a `connecting` plan as `planned (connecting): … Switch to GitHub editing in Settings › GitHub`. `course export SLUG [DIR]` (DIR default `./SLUG`, `--overwrite`) prints what it wrote and the check to run next.

## Deprecated aliases (frozen — CLAUDE.md, "Vocabulary")

- `_RENAMED_METHODS`: old method names (`competitions`, `deploy_agent`, `agent_games`, `submission_games`, `update_competition_link` → `update_course_challenge`, `reorder_module_competitions` → `reorder_module_challenges`, …) warn (`DeprecationWarning`, at the caller's line) and call the new method. An alias keeps its old signature: where the new method takes some arguments by position only, `_deprecated_alias` binds them itself, so `update_competition_link(module_id=2, competition_id=42, pass_threshold=50)` works. `test_an_alias_called_with_its_old_keywords_reaches_the_new_method` calls each alias with its old keywords (`_OLD_KEYWORD_CALLS`). The module raises at import if a target method is missing.
- `_KEYED_BY_SUBMISSION_METHODS` (`agent_status`, `submission_status`, `submission_overview` → `submission`) do the same and drop the old leading `challenge_id`.
- `_LEGACY_KWARGS`: old keyword names (`competition_id`, `agent_id`, `agent_name`, …) are accepted on every public method for a parameter it takes by keyword; passing both spellings raises `TypeError`.
- `_GONE_COMPETITION_METHODS` (`attach_competition`, `detach_competition`): their routes are gone; they raise `MLArenaError` with `COURSE_CHALLENGE_SENTENCE` and send nothing.
- Deprecated methods of their own, which warn the same way: `recent_replays` (→ `replays`), `author_course_from_dir` (→ `push_course`), and the compositions `course_students` (over `course_progress`), `creator_challenges` and `teacher_courses` (over `workspace`).
- `CompetitionNotFoundError` is `ChallengeNotFoundError`. `PermissionDeniedError` subclasses `AuthenticationError`, so `except AuthenticationError` still catches a 403.

## Auth scopes

Enforced by the backend ([`../../backend/PROCESS.md`](../../backend/PROCESS.md) "Auth"; `backend/app/core/auth.py`); the scope set is `API_KEY_SCOPES` in `modelmanager/modelmanager/api_keys.py`, and a stored `creator` / `teacher` key reads as `author` (`canonical_scope`).

- `user`: own submissions, chat as a participant, enroll, course reading, own lesson progress, own credits, `create_course`. A `user` route takes a key of any scope.
- `author`: `/api/teacher/*`, `/api/creator_challenge/*`, the chat and exercise staff routes, `workspace()`, `staffed()`, a course's or a challenge's `credit_usage`, `accept_terms()`, on what the user is staff of; an open challenge's creation and publishing need an admin besides.
- An `mlo_` token acts as a key of the scope it was exchanged for; its `author` scope reaches only an open challenge (a course route answers 403). An `mlc_` course key reaches `GET /api/auth/course_key` and its own course's bundle route only. Session-only (`SessionOnlyUser`) and admin (`AdminUser`) routes refuse every key and token.
- Public reads still send the token: `challenges`, `challenge` and `leaderboard` answer differently to an identified caller.

## Commands

```bash
pip install -e mlarena-sdk        # Python >= 3.10; requests + pyyaml; extras: [pandas], [video] (record_render's mp4)
python -c "import mlarena; c = mlarena.connect('mlk_…', base_url='http://localhost:4999'); print(c.challenges())"
MLARENA_API_KEY=mlk_… MLARENA_BASE_URL=http://localhost:4999 mlarena whoami   # or: python -m mlarena.cli whoami
```

The local backend is `http://localhost:4999` (`kubectl port-forward svc/backend 4999:4999`); seeded deterministic keys are in `tests-dummy/.dummy-keys.json` ([`../../tests-dummy/README.md`](../../tests-dummy/README.md)). Locally the OIDC audience is the console's URL, not the API's: `MLARENA_OIDC_AUDIENCE=http://localhost:3000` (the backend's `PUBLIC_BASE_URL`). `mlarena-sdk/` is its own repository, gitignored by the platform's.

## Tests

```bash
cd mlarena-sdk && uv run pytest -q tests     # offline unit tests (pytest, requests, pandas); not a bare `pytest` at the root
```

- One file per area under `tests/` (submissions and aliases, a folder as a submission, chat, exercises, course content, challenge authoring, course authoring, course challenges, terms, teams, the CLI and credentials, course GitHub, metrics, local eval and render); `test_local_render.py` skips without Pillow / imageio-ffmpeg. No test reaches a server.
- The SDK against a live backend is the platform's integration gate (`make test-integration-local`, [`../../tests-dummy/README.md`](../../tests-dummy/README.md)).
