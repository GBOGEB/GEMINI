#!/usr/bin/env bash
# Owner-run setup for issue #12: GitHub OIDC -> Google WIF -> read-only Drive census.
# Prints the plan by default. Changes Google Cloud and GitHub only with --apply.
# Creates no service-account key. Does not share the Drive folder: that is a manual step.
set -euo pipefail

REPO="GBOGEB/GEMINI"
REPO_ID="1255477343"          # stable numeric ID; a renamed or re-created repo cannot reuse it
OWNER_ID="202350393"
WORKFLOW_REF="GBOGEB/GEMINI/.github/workflows/drive_ingress.yml@refs/heads/main"
FOLDER_ID="1FnbajqBiIjL6Y4-_7tE1D515fNWvHsu3"
# Dedicated pool. Google binds the service account to a pool and an attribute, not to one
# provider, so any other provider in a shared pool could reach the same account.
POOL="gemini-drive-ingress"
PROVIDER="gemini-drive-ingress"
SA_NAME="gemini-drive-reader"

fail(){ printf 'WIF_SETUP_FAIL: %s\n' "$*" >&2; exit 2; }
usage(){ printf 'usage: %s <google-cloud-project-id> [--apply]\n' "$0" >&2; exit 2; }

PROJECT="${1:-}"; MODE="${2:-}"
[[ "$PROJECT" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] || usage
[[ -z "$MODE" || "$MODE" == "--apply" ]] || usage

SA_EMAIL="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
CONDITION="assertion.repository_id == '${REPO_ID}' && assertion.repository_owner_id == '${OWNER_ID}' && assertion.workflow_ref == '${WORKFLOW_REF}'"

if [[ "$MODE" == "--apply" ]]; then
  command -v gcloud >/dev/null || fail "gcloud is not installed"
  command -v gh >/dev/null || fail "gh is not installed"
  PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
  [[ "$PROJECT_NUMBER" =~ ^[0-9]+$ ]] || fail "cannot read the project number of $PROJECT"
else
  PROJECT_NUMBER="PROJECT_NUMBER"
fi

run(){
  if [[ "$MODE" == "--apply" ]]; then "$@"; else printf 'PLAN:'; printf ' %q' "$@"; printf '\n'; fi
}
# In plan mode nothing is queried, so every create step is listed.
exists(){ [[ "$MODE" == "--apply" ]] && "$@" >/dev/null 2>&1; }

POOL_NAME="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}"
PROVIDER_NAME="${POOL_NAME}/providers/${PROVIDER}"

run gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  drive.googleapis.com --project "$PROJECT"

exists gcloud iam service-accounts describe "$SA_EMAIL" --project "$PROJECT" ||
  run gcloud iam service-accounts create "$SA_NAME" --project "$PROJECT" \
    --display-name "GEMINI read-only Drive census"

exists gcloud iam workload-identity-pools describe "$POOL" --project "$PROJECT" --location global ||
  run gcloud iam workload-identity-pools create "$POOL" --project "$PROJECT" --location global \
    --display-name "GEMINI Drive ingress only"

# Refuse a pool that holds any other provider: its identities would share the binding below.
if [[ "$MODE" == "--apply" ]]; then
  OTHERS="$(gcloud iam workload-identity-pools providers list --project "$PROJECT" --location global \
    --workload-identity-pool "$POOL" --show-deleted --format='value(name.basename())')" \
    || fail "cannot list the providers in pool $POOL"
  OTHERS="$(printf '%s\n' "$OTHERS" | grep -vxF -e "$PROVIDER" -e '' || true)"
  [[ -z "$OTHERS" ]] || fail "pool $POOL also holds: ${OTHERS//$'\n'/, }; use a dedicated pool"
fi

PROVIDER_ARGS=("$PROVIDER" --project "$PROJECT" --location global --workload-identity-pool "$POOL"
  --issuer-uri "https://token.actions.githubusercontent.com"
  --attribute-mapping "google.subject=assertion.sub,attribute.repository_id=assertion.repository_id"
  --attribute-condition "$CONDITION")
if exists gcloud iam workload-identity-pools providers describe "$PROVIDER" --project "$PROJECT" \
    --location global --workload-identity-pool "$POOL"; then
  # Reset an existing provider to the narrow condition instead of trusting what is there.
  run gcloud iam workload-identity-pools providers update-oidc "${PROVIDER_ARGS[@]}"
else
  run gcloud iam workload-identity-pools providers create-oidc "${PROVIDER_ARGS[@]}"
fi

run gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" --project "$PROJECT" \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/${POOL_NAME}/attribute.repository_id/${REPO_ID}"

run gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo "$REPO" --body "$PROVIDER_NAME"
run gh variable set GCP_DRIVE_SERVICE_ACCOUNT --repo "$REPO" --body "$SA_EMAIL"

cat <<EOF

MANUAL STEP: share this Drive folder with ${SA_EMAIL} as Viewer (untick "Notify people"):
  https://drive.google.com/drive/folders/${FOLDER_ID}
THEN run one census from main:
  gh workflow run drive_ingress.yml --repo ${REPO} --ref main
MODE=${MODE:-plan-only}
EOF
