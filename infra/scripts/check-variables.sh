#!/bin/sh
# Checks the variable rules in a variables.tf for sign-in, the first people, n8n's allow list,
# Teams, a real Jira, Confluence, Langfuse and service health: good values pass, and plan refuses what platform-api,
# agent-runtime or the Portal would refuse, or what would open n8n wider than meant. It plans a module that holds only that
# file, so it needs no provider and no credentials. check.sh runs it in the Terraform image.
# Usage: check-variables.sh <variables.tf>
set -eu

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$1" "$work/variables.tf"
cd "$work"
terraform version | head -1
terraform init -input=false -no-color >/dev/null

ISSUER='https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0'
AUDIENCE='66666666-7777-8888-9999-000000000000'
CLIENT='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
SCOPE="openid profile offline_access api://$AUDIENCE/access_as_user"
nl='
'
failures=0

# expect <accepted|refused> <variable> <label> [-var name=value ...]
# A later -var for the same name wins, so each case overrides only what it tests.
expect() {
  want=$1
  variable=$2
  label=$3
  shift 3
  if out=$(terraform plan -input=false -no-color -lock=false \
    -var subscription_id=00000000-0000-0000-0000-000000000000 -var image_tag=test \
    -var n8n_owner_email=owner@example.test -var "oidc_issuer=$ISSUER" \
    -var "oidc_audience=$AUDIENCE" -var "oidc_client_id=$CLIENT" -var "oidc_scope=$SCOPE" \
    "$@" 2>&1); then
    got=accepted
  else
    got=refused
  fi
  # A sensitive variable's error names its block, not its value.
  message=$(printf '%s\n' "$out" | awk '/ var\.|: variable "/{f=1; next} /^This was checked/{f=0} /^ *(├|│)/{next} f && NF {printf "%s ", $0}')
  if [ "$got" = "$want" ] && { [ "$got" = accepted ] || printf '%s' "$out" | grep -q -e "var\.$variable " -e ": variable \"$variable\" {"; }; then
    echo "ok    $got  $label${message:+: $message}"
  else
    echo "FAIL  $label: wanted $want for $variable, got $got"
    printf '%s\n' "$out"
    failures=$((failures + 1))
  fi
}

expect accepted - "Entra values, no keys URL, no GitHub token"
expect accepted - "a keys URL" -var oidc_jwks_url=https://login.microsoftonline.com/t/discovery/v2.0/keys
expect accepted - "the first people, the Operator also an Approver" \
  -var first_operator=op@example.test -var first_approvers=op@example.test,ap@example.test
expect accepted - "the first people with spaces and capitals" \
  -var 'first_operator= Op@Example.test ' -var 'first_approvers=Op@Example.test , ap@example.test'
expect accepted - "the first Admins on their own" -var 'first_admins=ad@example.test, Op@Example.test '
expect accepted - "n8n's editor open to every address" -var n8n_editor_external=true
expect accepted - "n8n's editor open to one address" \
  -var n8n_editor_external=true -var n8n_editor_allowed_ips=203.0.113.7
expect accepted - "n8n editor addresses and a range, with spaces" \
  -var n8n_editor_external=true -var 'n8n_editor_allowed_ips= 203.0.113.7/32 , 198.51.100.0/24'
expect accepted - "n8n editor addresses kept while the editor is closed" -var n8n_editor_allowed_ips=203.0.113.7
expect accepted - "other inside ranges for n8n" -var n8n_internal_allowed_cidrs=100.100.0.0/16,203.0.113.9
expect accepted - "a Teams webhook and channel" \
  -var 'teams_webhook_url=https://prod.example.logic.azure.com/workflows/a/triggers/manual/run?sig=x' \
  -var 'teams_channel=CODESparks Support'
expect accepted - "a Tell flow and its email list" \
  -var 'teams_tell_webhook_url=https://prod.example.logic.azure.com/workflows/b/triggers/manual/run?sig=x' \
  -var 'tell_email_to=ops@codesparks.example, lead@codesparks.example'
expect accepted - "the team's email list alone, a plain setting" -var 'tell_email_to=ops@codesparks.example'

expect accepted - "a Data Center Jira" -var jira_base_url=https://jira.example.test -var jira_api_token=pat
expect accepted - "a Cloud Jira with its email" -var jira_base_url=https://example.atlassian.net \
  -var jira_api_flavor=cloud -var jira_api_token=t -var jira_email=bot@example.test
expect accepted - "a Jira address with a port and a path" -var jira_base_url=https://jira.example.test:8443/jira -var jira_api_token=pat
expect accepted - "a Jira browse address and another project" \
  -var 'jira_browse_url=https://jira.example.test/browse/{key}' -var watchlist_jira_project=AB_1
expect accepted - "another team time zone" -var team_time_zone=America/Argentina/Buenos_Aires
expect accepted - "UTC as the team time zone" -var team_time_zone=UTC
expect accepted - "the AI-led Planner" -var planner_mode=ai_led
expect accepted - "the Planner's task state" -var planner_task_state=on
expect accepted - "the Planner without chat memory" -var planner_task_state=off

expect refused oidc_issuer "issuer over http" -var oidc_issuer=http://mock-oidc:8080/default
expect refused oidc_issuer "issuer with no host" -var oidc_issuer=https:///tenant/v2.0
expect refused oidc_issuer "issuer with a query" -var "oidc_issuer=$ISSUER?x=1"
expect refused oidc_issuer "issuer with a fragment" -var "oidc_issuer=$ISSUER#x"
expect refused oidc_issuer "issuer with a quote" -var 'oidc_issuer=https://login.example.test/"/v2.0'
expect refused oidc_issuer "issuer on two lines" -var "oidc_issuer=$ISSUER$nl\"; add_header X-Injected 1; #"
expect refused oidc_issuer "issuer not set" -var oidc_issuer=

expect refused oidc_jwks_url "keys URL over http" -var oidc_jwks_url=http://idp.test/keys
expect refused oidc_jwks_url "keys URL with a query" -var 'oidc_jwks_url=https://idp.test/keys?x=1'

expect refused oidc_audience "audience not set" -var oidc_audience=

expect refused teams_webhook_url "Teams webhook over http" -var teams_webhook_url=http://hook.example.test/run
expect accepted - "a requests webhook and an NVD key" \
  -var 'teams_requests_webhook_url=https://prod.example.logic.azure.com/workflows/c/triggers/manual/run?sig=x' -var nvd_api_key=example-nvd-key
expect refused teams_requests_webhook_url "requests webhook over http" -var teams_requests_webhook_url=http://hook.example.test/run
expect refused nvd_api_key "NVD key with a space" -var 'nvd_api_key=two words'
expect refused teams_tell_webhook_url "Tell flow over http" -var teams_tell_webhook_url=http://hook.example.test/run
expect refused tell_email_to "Tell flow with no email list" \
  -var 'teams_tell_webhook_url=https://prod.example.logic.azure.com/workflows/b/triggers/manual/run?sig=x'
expect refused tell_email_to "email list with a name in it" -var 'tell_email_to=ops@codesparks.example, Ops Team'
expect refused teams_channel "Teams channel on two lines" -var "teams_channel=Ops${nl}Other"
expect refused team_time_zone "a zone written as words" -var 'team_time_zone=Singapore Time'
expect refused team_time_zone "a zone written as an offset" -var 'team_time_zone=+08:00'
expect refused planner_mode "a Planner that doesn't exist" -var planner_mode=free
expect refused planner_task_state "a task state that is neither on nor off" -var planner_task_state=yes
expect refused oidc_audience "audience as the api:// URI" -var "oidc_audience=api://$AUDIENCE"

expect refused oidc_client_id "client ID not set" -var oidc_client_id=
expect refused oidc_client_id "client ID with a space" -var 'oidc_client_id=portal app'
expect refused oidc_client_id "client ID with a quote" -var 'oidc_client_id=portal"'
expect refused oidc_client_id "client ID on two lines" -var "oidc_client_id=$CLIENT$nl'; return 200 'x"

expect refused oidc_scope "scope not set" -var oidc_scope=
expect refused oidc_scope "scope without openid" -var 'oidc_scope=profile offline_access'
expect refused oidc_scope "scope with openidx only" -var 'oidc_scope=openidx profile'
expect refused oidc_scope "scope with a quote" -var 'oidc_scope=openid pro"file'
expect refused oidc_scope "scope with two spaces" -var 'oidc_scope=openid  profile'
expect refused oidc_scope "scope on two lines" -var "oidc_scope=$SCOPE$nl\"}"

expect refused first_approvers "an Operator and no Approvers" -var first_operator=op@example.test
expect refused first_approvers "Approvers and no Operator" -var first_approvers=a@example.test,b@example.test
expect refused first_approvers "one Approver" -var first_operator=op@example.test -var first_approvers=a@example.test
expect refused first_approvers "three Approvers" \
  -var first_operator=op@example.test -var first_approvers=a@example.test,b@example.test,c@example.test
expect refused first_approvers "the same Approver twice" \
  -var first_operator=op@example.test -var first_approvers=a@example.test,A@Example.test
expect refused first_approvers "an Approver that is not an email" \
  -var first_operator=op@example.test -var first_approvers=a@example.test,bob
expect refused first_operator "an Operator that is not an email" \
  -var first_operator=alice -var first_approvers=a@example.test,b@example.test
expect refused first_admins "one Admin" -var first_admins=a@example.test
expect refused first_admins "three Admins" -var first_admins=a@example.test,b@example.test,c@example.test
expect refused first_admins "the same Admin twice" -var first_admins=a@example.test,A@Example.test
expect refused first_admins "an Admin that is not an email" -var first_admins=a@example.test,bob

expect refused n8n_editor_allowed_ips "an n8n editor address that is a name" -var n8n_editor_allowed_ips=my-laptop
expect refused n8n_editor_allowed_ips "an n8n editor address past 255" -var n8n_editor_allowed_ips=203.0.113.256
expect refused n8n_editor_allowed_ips "an n8n editor address with a leading zero" -var n8n_editor_allowed_ips=203.0.113.07
expect refused n8n_editor_allowed_ips "an IPv6 n8n editor address" -var n8n_editor_allowed_ips=2001:db8::1
expect refused n8n_editor_allowed_ips "an n8n editor prefix past 32" -var n8n_editor_allowed_ips=203.0.113.7/33
expect refused n8n_editor_allowed_ips "the whole internet for n8n's editor" -var n8n_editor_allowed_ips=0.0.0.0/0
expect refused n8n_editor_allowed_ips "an n8n editor range wider than /16" -var n8n_editor_allowed_ips=198.50.0.0/15
expect refused n8n_editor_allowed_ips "an n8n editor range that starts mid-range" -var n8n_editor_allowed_ips=198.51.100.7/24
expect refused n8n_editor_allowed_ips "a home network address for n8n's editor" -var n8n_editor_allowed_ips=192.168.1.23
expect refused n8n_editor_allowed_ips "an inside address for n8n's editor" -var n8n_editor_allowed_ips=100.100.0.51
expect refused n8n_editor_allowed_ips "a good n8n editor address and a bad one" -var n8n_editor_allowed_ips=203.0.113.7,10.0.0.1
expect refused n8n_internal_allowed_cidrs "an inside range that is a word" -var n8n_internal_allowed_cidrs=internal
expect refused n8n_internal_allowed_cidrs "an inside range wider than /16" -var n8n_internal_allowed_cidrs=100.64.0.0/10
expect refused n8n_internal_allowed_cidrs "an inside range that starts mid-range" -var n8n_internal_allowed_cidrs=100.100.0.51/17
expect accepted - "systems on a private network" -var 'private_system_hosts= GitLab.ncs.example , jira.ncs.example'
expect refused private_system_hosts "a range of private addresses" -var private_system_hosts=10.0.0.0/8
expect refused private_system_hosts "a private address" -var private_system_hosts=10.1.2.3
expect refused private_system_hosts "a whole private domain" -var 'private_system_hosts=*.ncs.example'
expect refused private_system_hosts "one of the platform's own apps" -var private_system_hosts=jira.ncs.example,agent-runtime
expect refused private_system_hosts "one of the platform's own apps by its whole name" \
  -var private_system_hosts=n8n.internal.sim.southeastasia.azurecontainerapps.io
expect accepted - "a company's certificates" -var "company_certificates=-----BEGIN CERTIFICATE-----${nl}bWFkZS11cA==${nl}-----END CERTIFICATE-----"
expect refused company_certificates "the name of a certificate file" -var company_certificates=ncs.pem
expect refused company_certificates "a company's certificates with a key" \
  -var "company_certificates=-----BEGIN CERTIFICATE-----${nl}a${nl}-----END CERTIFICATE-----${nl}-----BEGIN ""PRIVATE KEY-----"
expect refused jira_base_url "a Jira over http" -var jira_base_url=http://jira.example.test -var jira_api_token=pat
expect accepted - "a Confluence with its token and pages" -var confluence_base_url=https://example.atlassian.net/wiki \
  -var confluence_api_token=t -var confluence_email=bot@example.test -var 'confluence_pages=123456=Software inventory; 7=Patches'
expect accepted - "a Confluence that borrows Jira's token" -var jira_base_url=https://example.atlassian.net \
  -var jira_api_flavor=cloud -var jira_api_token=t -var jira_email=bot@example.test \
  -var confluence_base_url=https://example.atlassian.net/wiki -var 'confluence_pages=123456=Software inventory'
expect refused confluence_base_url "a Confluence over http" -var confluence_base_url=http://wiki.example.test \
  -var confluence_api_token=t -var 'confluence_pages=1=A'
expect refused confluence_api_token "a Confluence with no token" -var confluence_base_url=https://wiki.example.test \
  -var 'confluence_pages=1=A'
expect refused confluence_pages "a Confluence with no pages" -var confluence_base_url=https://wiki.example.test \
  -var confluence_api_token=t
expect refused confluence_pages "a Confluence page with no id" -var confluence_base_url=https://wiki.example.test \
  -var confluence_api_token=t -var 'confluence_pages=Software inventory'
expect refused jira_api_token "a Jira with no token" -var jira_base_url=https://jira.example.test
expect refused jira_api_flavor "a Jira flavor that is not one" -var jira_api_flavor=server
expect refused jira_email "a Cloud Jira with no email" -var jira_base_url=https://example.atlassian.net \
  -var jira_api_flavor=cloud -var jira_api_token=t
expect refused jira_browse_url "a Jira browse address with no key" -var jira_browse_url=https://jira.example.test/browse/
expect refused jira_browse_url "a Jira browse address with a query" -var 'jira_browse_url=https://jira.example.test/browse/{key}?x=1'
expect refused jira_browse_url "a Jira browse host with an underscore" -var 'jira_browse_url=https://jira_1.example.test/browse/{key}'
expect refused jira_browse_url "a Jira browse address with no path" -var 'jira_browse_url=https://jira.example.test{key}'
expect refused jira_base_url "a Jira host with an underscore" -var jira_base_url=https://jira_1.example.test -var jira_api_token=pat
expect refused watchlist_jira_project "a project key in small letters" -var watchlist_jira_project=ops
expect refused watchlist_jira_project "a one-letter project key" -var watchlist_jira_project=A

LANGFUSE_APP=12345678-1234-1234-1234-123456789012
DEPLOYER=87654321-4321-4321-4321-210987654321
expect accepted - "Langfuse on with its owner, Entra app and deployer" -var langfuse_enabled=true \
  -var langfuse_owner_email=lead@example.test -var "langfuse_entra_client_id=$LANGFUSE_APP" \
  -var "deploy_principal_object_id=$DEPLOYER"
expect refused deploy_principal_object_id "Langfuse on with no deployer" -var langfuse_enabled=true \
  -var langfuse_owner_email=lead@example.test -var "langfuse_entra_client_id=$LANGFUSE_APP"
expect accepted - "the team's addresses for Langfuse, with spaces" -var 'langfuse_allowed_ips= 203.0.113.7 , 198.51.100.0/24'
expect accepted - "an email for Langfuse's alerts" -var langfuse_alert_email=ops@example.test
expect refused langfuse_owner_email "Langfuse on with no owner" -var langfuse_enabled=true \
  -var "langfuse_entra_client_id=$LANGFUSE_APP" -var "deploy_principal_object_id=$DEPLOYER"
expect refused langfuse_entra_client_id "Langfuse on with no Entra app" -var langfuse_enabled=true \
  -var langfuse_owner_email=lead@example.test -var "deploy_principal_object_id=$DEPLOYER"
expect refused langfuse_enabled "Langfuse on with an issuer outside Entra" -var langfuse_enabled=true \
  -var langfuse_owner_email=lead@example.test -var "langfuse_entra_client_id=$LANGFUSE_APP" \
  -var "deploy_principal_object_id=$DEPLOYER" \
  -var oidc_issuer=https://idp.example.test/realms/team
expect refused langfuse_allowed_ips "a home network address for Langfuse" -var langfuse_allowed_ips=192.168.1.23
expect refused langfuse_allowed_ips "the whole internet for Langfuse" -var langfuse_allowed_ips=0.0.0.0/0
expect refused langfuse_alert_email "an alert email that is a name" -var 'langfuse_alert_email=Ops Team'

HEALTH_TAG=0123456789abcdef0123456789abcdef01234567
expect accepted - "service health on with its images, Entra app and email" -var service_health_enabled=true \
  -var "service_health_image_tag=$HEALTH_TAG" -var "service_health_entra_client_id=$LANGFUSE_APP" \
  -var service_health_alert_email=ops@example.test -var 'service_health_allowed_ips= 203.0.113.7 , 198.51.100.0/24'
expect refused service_health_image_tag "service health on with a branch for a tag" -var service_health_enabled=true \
  -var service_health_image_tag=main -var "service_health_entra_client_id=$LANGFUSE_APP" \
  -var service_health_alert_email=ops@example.test
expect refused service_health_entra_client_id "service health on with no Entra app" -var service_health_enabled=true \
  -var "service_health_image_tag=$HEALTH_TAG" -var service_health_alert_email=ops@example.test
expect refused service_health_alert_email "service health on with nobody to email" -var service_health_enabled=true \
  -var "service_health_image_tag=$HEALTH_TAG" -var "service_health_entra_client_id=$LANGFUSE_APP"
expect refused service_health_enabled "service health on with an issuer outside Entra" -var service_health_enabled=true \
  -var "service_health_image_tag=$HEALTH_TAG" -var "service_health_entra_client_id=$LANGFUSE_APP" \
  -var service_health_alert_email=ops@example.test -var oidc_issuer=https://idp.example.test/realms/team
expect refused service_health_allowed_ips "a home network address for Grafana" -var service_health_allowed_ips=192.168.1.23
expect refused service_health_allowed_ips "the whole internet for Grafana" -var service_health_allowed_ips=0.0.0.0/0

if [ "$failures" = 0 ]; then
  echo "check-variables.sh: all cases behaved as expected"
else
  echo "check-variables.sh: $failures case(s) failed"
  exit 1
fi
