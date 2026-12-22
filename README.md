# festival-platform

A serverless platform for running a film festival: teams submit a film and upload the video, judges score blind, and organisers watch a live leaderboard. Everything is defined as code (Terraform) and deployed by GitHub Actions with no stored AWS keys.

It is modelled on a real problem: running an inter-college festival with 60+ participating teams, where registrations, file collection and judging were handled by hand.

> **Data note:** this repository contains no real participant data. Use synthetic data for demos.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    A[Submission form]
    B[Judge / admin portal]
  end

  A -->|HTML, JS| CF[CloudFront]
  B --> CF
  CF -->|OAC, private| S3S[(S3 site bucket)]

  A -->|POST /submissions| API[API Gateway HTTP API]
  B -->|JWT| API
  B -. sign in .-> COG[Cognito user pool]
  COG -. JWT authorizer .-> API

  API --> L1[Lambda: submit]
  API --> L3[Lambda: manage]
  L1 --> DDB[(DynamoDB)]
  L3 --> DDB
  A -->|presigned POST| S3U[(S3 uploads bucket)]
  S3U -->|ObjectCreated| L2[Lambda: on_upload]
  L2 --> DDB
  L2 -. optional .-> SES[SES email]

  L1 & L2 & L3 --> CW[CloudWatch logs and alarms]
  CW --> SNS[SNS alerts]
```

**Flow:** the form calls `POST /submissions`, which stores the entry as `PENDING_UPLOAD` and returns a short-lived presigned POST. The browser uploads the video straight to S3, so large files never pass through API Gateway or Lambda. When the object lands, S3 triggers `on_upload`, which flips the entry to `RECEIVED` and (optionally) emails the team. Judges sign in through Cognito and score `RECEIVED` films; admins see the leaderboard.

## Design decisions

| Decision | Why |
|---|---|
| Presigned POST with a size limit | Uploads go direct to S3. The `content-length-range` condition enforces the size cap on S3's side, not just in the browser. |
| Status only flips on the S3 event | A submission counts as received only if the file actually arrived. The update is conditional, so replays or stray keys are ignored. |
| Blind judging | The judge view omits team names and emails on the server. Hiding them in the UI alone would not be enough. |
| Cognito groups (`admin`, `judge`) | Roles are enforced inside the Lambda from the verified JWT claims, on top of the API Gateway JWT authorizer. |
| One IAM role per function | Each function can only touch what it needs (for example `submit` can put items and write uploads, nothing else). |
| GitHub OIDC instead of access keys | The deploy role trusts one repository and one GitHub environment. There are no long-lived credentials to leak. |
| Single-table DynamoDB with one GSI | Listing submissions and scores each take one query. Fine at festival scale (hundreds of items). |
| DOM built with `textContent` | Team-supplied text can never execute as HTML in the portal. |
| Honeypot field and API throttling | Cheap abuse protection for the one public write endpoint (`POST /submissions` is limited to 2 req/s, burst 5). |
| CloudWatch alarms to SNS | Lambda errors and API 5xx responses send an email so failures are noticed. |

## Repository layout

```
backend/src/       Lambda functions (Python 3.13): submit, on_upload, manage, common
backend/tests/     pytest + moto tests (no AWS account needed)
frontend/          Static pages: index.html (submit) and portal.html (judges/admins)
infra/             Terraform: storage, database, auth, backend/API, CDN, monitoring
bootstrap/         One-time CloudFormation template: state bucket + GitHub OIDC deploy role
.github/workflows/ ci.yml (tests, validate), deploy.yml, destroy.yml (manual)
```

## Deploy it

You need an AWS account and this repository on GitHub. Region defaults to `ap-south-1` (Mumbai).

**1. Bootstrap (once, about 5 minutes).** In the AWS console open CloudFormation, then Create stack, upload `bootstrap/bootstrap.yaml`, and set `GitHubOwner` to your GitHub username. Leave the other defaults. When it finishes, open the stack's Outputs tab and copy `DeployRoleArn` and `StateBucketName`.

**2. Add repository variables.** In GitHub: Settings, Secrets and variables, Actions, Variables tab. Create:

| Variable | Value |
|---|---|
| `AWS_ROLE_ARN` | `DeployRoleArn` from step 1 |
| `TF_STATE_BUCKET` | `StateBucketName` from step 1 |
| `ADMIN_EMAILS` | JSON list, e.g. `["you@example.com"]` |
| `JUDGE_EMAILS` | JSON list, e.g. `["judge1@example.com"]` |
| `ALERT_EMAIL` | optional, receives alarm emails |
| `EVENT_NAME`, `AWS_REGION` | optional |

**3. Deploy.** Push to `main` (or run the Deploy workflow manually). The job runs the tests, `terraform plan` and `apply`, then clears the CloudFront cache. The run summary shows the site and API URLs.

**4. Sign in.** Cognito emails each admin/judge a temporary password. Open `/portal.html`, sign in, and choose a new password.

If a deploy fails with `AccessDenied`, the error names the missing action. Add it to `DeployPolicy` in `bootstrap/bootstrap.yaml` and update the stack.

**Tear down.** Run the Destroy workflow (type `destroy`). The bootstrap stack and its state bucket stay until you delete them yourself.

## Run the tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest tests -q
```

The tests use [moto](https://github.com/getmoto/moto) to emulate DynamoDB and S3, so they run offline.

## Run the site locally

Deploy once, then create `frontend/config.js` (git-ignored) with your stack's outputs:

```js
window.APP_CONFIG = {
  apiUrl: "https://<api-id>.execute-api.ap-south-1.amazonaws.com",
  region: "ap-south-1",
  clientId: "<user_pool_client_id>",
  categories: ["Short Film", "Documentary", "Reel"],
  eventName: "Demo Film Festival",
  maxUploadMb: 500,
};
```

Then `cd frontend && python -m http.server 8080` and open `http://localhost:8080`. The API already allows that origin.

## Known limits and next steps

- **No virus or content scanning** on uploads. Only file extension and size are checked.
- **SES starts in sandbox mode**, so confirmation emails are off by default (`enable_email = false`). Verify a sender address and set the variables to turn them on.
- **Tokens live in `sessionStorage`.** That is fine for a static site with no third-party scripts, but a hosted Cognito login with PKCE would be stronger.
- **Default CloudFront domain.** A custom domain (Route 53 + ACM) is the next step.
- **Admins are not required to use MFA.** Cognito supports TOTP; enabling it is a small change in `infra/auth.tf`.
- **Deploy role trade-off.** It can create IAM roles, but only under this project's name prefix and only with the Lambda logging policy attached.
- Ideas: per-judge assignments, score export to CSV, an audit log, a WAF rule on the public endpoint.

## Cost

At festival scale, almost everything stays inside free or very low usage tiers. Video storage in S3 is the main cost, and it grows with the number and size of submissions. Estimate your own numbers with the AWS Pricing Calculator, and set an AWS Budgets alert before deploying.
