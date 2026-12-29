# Hands-on | Real-time chat with Amazon Bedrock ConverseStream and API Gateway WebSockets

**English** · [Português (Brasil)](README.pt-BR.md)

When you ask a chat assistant a question, you start reading as soon as the first line appears. You might even spot something you want to change before the assistant finishes. What happens if you press **Stop generating** while the model is still writing?

Streaming has two parts here. Amazon Bedrock delivers pieces of a response to your application. Your application decides when to forward them to the browser. A WebSocket lets the browser send a cancellation request back over that same connection.

**Intermediate · 30–45 min · us-east-1**

## The use case

Imagine you work on a travel booking site. A customer asks for a week in Italy, then remembers to mention two young children. Your assistant, **Wayline**, needs to adapt the itinerary without asking for the cities again. If the customer interrupts a draft, the next answer should use only completed exchanges.

You’ll deploy a working chat, measure when the first text arrives, interrupt a response and inspect what survives a reconnect. Everything you need is in this repository. Travel suggestions are synthetic examples with no live timetable lookup.

## Architecture and message flow

![Follow the request from the browser to Nova Lite and back.](architecture/chat-en.png)

*Follow the request from the browser to Nova Lite and back.* · [Editable SVG](architecture/chat-en.svg)

1. **Sign in.** Amplify Hosting serves the static page. The browser authenticates with Amazon Cognito and keeps the access token in memory.

2. **Connect.** The HTTP API validates the JWT on `POST /ticket`. The browser uses the resulting single-use ticket to open a WebSocket. The access token stays out of the socket URL.

3. **Route.** API Gateway invokes the Router Lambda. On `$connect` it checks the origin and consumes the ticket, valid for 45 seconds. Subsequent messages select a route by action.

4. **Share state.** Both functions use DynamoDB. The connection ID identifies where to send text. The authenticated user and session ID identify which conversation to load. A request ID separates individual generations.

5. **Start work.** Router invokes Worker asynchronously. Router can handle a new `cancel` event while Worker is reading the response.

6. **Generate.** Worker sends up to three previous completed exchanges and the current prompt to Nova Lite using a US inference profile. The guarded mode adds a synchronous word check.

7. **Deliver.** Worker calls the API Gateway Management API with `PostToConnection`. The browser handles `start`, numbered `delta` messages and a final `end` event.

8. **Observe.** Compare Lambda metrics, sampled traces and Worker logs with the browser clock. Each measures a different part of the journey.

<details><summary>Message sequence</summary>

```mermaid
sequenceDiagram
    participant UI as Wayline
    participant API as API Gateway
    participant R as Router
    participant W as Worker
    participant B as Bedrock
    UI->>API: POST /ticket (JWT)
    API->>R: POST /ticket
    R-->>API: ticket
    API-->>UI: ticket
    UI->>API: WebSocket
    API->>R: $connect
    UI->>API: sendMessage
    API->>R: sendMessage
    R-)W: Invoke (Event)
    W->>B: ConverseStream
    loop delta
        B-->>W: contentBlockDelta
        W->>API: PostToConnection
        API-->>UI: delta
    end
    W->>API: end
    API-->>UI: end
```

</details>

## Prerequisites

- An AWS sandbox account in **US East (N. Virginia)** with CloudShell, Git, Python 3 and Boto3. Use the standard CloudShell environment. No local installation or previous lab is required.

- Permission to create and remove the resources in [the template](code/stack.py), pass IAM roles, deploy Amplify, administer the lab user and invoke Amazon Nova Lite through `us.amazon.nova-lite-v1:0`. Check organizational restrictions on US cross-Region inference.

- A browser that allows WebSockets. Use fictional data and a disposable password. The sign-in page is public while the stack exists.

**Cost.** Model tokens, guardrail checks, hosting, WebSocket minutes and messages, Lambda, DynamoDB and monitoring can incur charges. Review [Bedrock](https://aws.amazon.com/bedrock/pricing/) and [Amplify](https://aws.amazon.com/amplify/pricing/) pricing. The stack has no spending cap. Delete it after testing.

## Hands-on

### 1. Deploy the lab

#### Explore the project

📂 **bedrock-live-chat-lab/**<br>
├─ 📄 [`code/stack.py`](code/stack.py) — defines both APIs<br>
├─ 📄 [`code/chat.py`](code/chat.py) — streams replies<br>
└─ 📄 [`lab.py`](lab.py) — deploys and hosts the chat

☁️ **What gets created** · `lab.py create` — Cognito handles sign-in. API Gateway provides HTTP and WebSocket routes, Lambda streams text and DynamoDB holds state. The host step publishes the UI on Amplify.

Sign in to the AWS console, choose **N. Virginia** and open **CloudShell** from the top bar. Wait for the prompt and run the commands below.

```bash
git clone https://github.com/higorbarbosa/bedrock-live-chat-lab.git
cd bedrock-live-chat-lab
ls -1
```

Check that the listing includes `code`. If it’s missing, check your directory with `pwd` before continuing.

```bash
python3 lab.py create
```

CloudFormation creates a stack named `trip-xxxxxxxx`. Keep the hidden `.live.json` file in this folder until cleanup. It tells each command which stack belongs to you. If the terminal closes, return to this directory and run `python3 lab.py status`.

![The stack inventory ends with 30 resources. UPDATE_COMPLETE reflects a revision during testing. A fresh deployment shows CREATE_COMPLETE.](images/stack.png)

*The stack inventory ends with 30 resources. UPDATE_COMPLETE reflects a revision during testing. A fresh deployment shows CREATE_COMPLETE.*

### 2. Follow a message through API Gateway

```bash
python3 lab.py routes
```

![The ticket API checks the token. The socket routes share a Lambda integration.](images/routes.png)

*The ticket API checks the token. The socket routes share a Lambda integration.*

Open **API Gateway → APIs** in a second tab. Find the two entries with your stack prefix. The one ending in `-tickets` handles the HTTP request before the browser opens the persistent connection.

![Check the Protocol column to distinguish the two endpoints.](images/apis.png)

*Check the Protocol column to distinguish the two endpoints.*

Select the **WebSocket** API and open **Routes → $connect**. Why does the terminal show `NONE`? This route has no API Gateway authorizer. The integration itself rejects a missing, expired or previously consumed ticket. Inspect [router](code/chat.py) before changing access settings.

![The connection is accepted only after the integration validates the ticket.](images/connect.png)

*The connection is accepted only after the integration validates the ticket.*

Choose **sendMessage → Integration request**. When the browser sends JSON with `"action": "sendMessage"`, the expression `$request.body.action` selects this route. The proxy integration passes the event to Router.

![The Lambda function link opens the request handler.](images/integration.png)

*The Lambda function link opens the request handler.*

![Router receives API Gateway events and delegates generation to Worker.](images/router.png)

*Router receives API Gateway events and delegates generation to Worker.*

### 3. Publish and sign in

In CloudShell, run the first command on its own. At the hidden prompt enter a unique password of at least 16 characters with upper and lowercase letters, a number and a symbol. Wait for `traveler CONFIRMED`.

```bash
python3 lab.py user
```

```bash
python3 lab.py host
```

![Once Amplify reports SUCCEED, open the URL printed by your deployment.](images/host.png)

*Once Amplify reports SUCCEED, open the URL printed by your deployment.*

![Use traveler and the password you just created. Registration is disabled.](images/login.png)

*Use traveler and the password you just created. Registration is disabled.*

![Look for a connection ID, a session ID and zero messages in the timeline.](images/ready.png)

*Look for a connection ID, a session ID and zero messages in the timeline.*

### 4. Measure when reading can begin

Select **Buffered** under **Response mode** and click **Compare three response modes**. Despite its name, this shortcut sends one prompt using the selected mode. It asks for three day trips from Rome by train.

![The WebSocket is open and the browser is waiting for text.](images/waiting.png)

*The WebSocket is open and the browser is waiting for text.*

![The first request after deployment took 2,436 ms to deliver text. Worker started at 1,877 ms.](images/warmup.png)

*The first request after deployment took 2,436 ms to deliver text. Worker started at 1,877 ms.*

Keep that first run separate. Click **New chat** before each of the next three runs. Select the indicated mode, click the same shortcut, and wait for **complete**. Check that **History sent** is zero each time. This keeps the prompt and context consistent while reusing the socket.

![Buffered uses Converse. All the text arrives in a single message.](images/buffer.png)

*Buffered uses Converse. All the text arrives in a single message.*

![WebSocket streaming uses ConverseStream. The first of three chunks arrives at 719 ms.](images/stream.png)

*WebSocket streaming uses ConverseStream. The first of three chunks arrives at 719 ms.*

![Stream + Guardrail evaluates content synchronously before releasing text.](images/guard.png)

*Stream + Guardrail evaluates content synchronously before releasing text.*

| Mode | First text (ms) | Total (ms) | Chunks | Tokens in / out |
|---|---:|---:|---:|---:|
| Buffered | 921 | 957 | 1 | 53 / 47 |
| WebSocket streaming | 719 | 1073 | 3 | 53 / 57 |
| Stream + Guardrail | 1792 | 1856 | 2 | 53 / 54 |

The first streaming text arrived **202 ms earlier**, yet the response finished **116 ms later**. All three calls used the same WebSocket. The difference is how Worker obtains and releases text. The guarded run also used a word filter. One observation per mode, with different output lengths, cannot establish a general speedup or isolate the cost of moderation.

[The browser](web/app.js) starts its clock just before sending the request. **First text** records the first nonempty text event handled by the UI. **Total time** ends at the terminal event. This approximates user-perceived TTFT and excludes login. It does not measure screen paint or model-only latency. Worker sends the first text immediately, then groups deltas roughly every 160 ms as events arrive, flushing at the end. A chunk can contain multiple tokens.

### 5. Trigger the guardrail

Start a new chat, keep **Stream + Guardrail** selected and send **Plan a visit to ORBITBAN.** The stack adds that invented word to a DRAFT guardrail. Worker sets `streamProcessingMode` to `sync` for this mode only.

![The one text chunk is the configured refusal. The status is blocked and the reported token counts are zero.](images/blocked.png)

*The one text chunk is the configured refusal. The status is blocked and the reported token counts are zero.*

### 6. Restore a conversation

Choose **New chat → WebSocket streaming → Seven days in Italy**. Wait for the itinerary to finish.

![The first request names Rome, Florence and Venice.](images/italy.png)

*The first request names Rome, Florence and Venice.*

In the same thread, type **Adapt that same itinerary for two children aged 5 and 8. Keep the same cities and suggest one activity per city.**

![The follow-up deliberately leaves out the city names.](images/follow.png)

*The follow-up deliberately leaves out the city names.*

Press **Enter**. Look at **History sent** and the input token count. Worker loaded the previous question and answer from DynamoDB and included both in this call.

![One prior exchange is in context. Input rose from 55 to 226 tokens with the follow-up and its history.](images/family.png)

*One prior exchange is in context. Input rose from 55 to 226 tokens with the follow-up and its history.*

Record both IDs, then click **Reconnect** in the header. A fresh ticket opens another connection. The session ID stays in this tab’s session storage. Check the timeline for four messages. The timing cards still show the last generation.

![The connection changed. The same session restored two questions and two answers.](images/reconnect.png)

*The connection changed. The same session restored two questions and two answers.*

### 7. Stop a response already in flight

Choose **New chat** and keep **WebSocket streaming**. Send the following longer prompt. As soon as text appears, click **Stop generating**. If the answer finishes first, repeat in another new chat.

> Write a detailed 14-day itinerary in Italy with 3 sentences for each day. Include meals, transport and sightseeing.

![Cancellation was requested at 774 ms. A second chunk arrived at 914 ms before cancellation was confirmed at 1,180 ms.](images/cancel.png)

*Cancellation was requested at 774 ms. A second chunk arrived at 914 ms before cancellation was confirmed at 1,180 ms.*

Router marks the running job as cancelled. Worker checks the job and connection before forwarding more text and closes the stream on exit. Cancellation is cooperative. Data already in transit can arrive and you cannot infer billing from missing usage metadata.

Click **Reconnect** again. How many messages came back?

![Zero messages. The cancelled draft was visible locally but never entered the saved conversation.](images/empty.png)

*Zero messages. The cancelled draft was visible locally but never entered the saved conversation.*

### 8. Recover from a midstream interruption

Select **Interrupt after 5 chunks** and paste the same 14-day prompt. Press **Enter** and let the application stop on its own. Use a longer request if your response fits in fewer than five chunks.

![The fault is enabled for this request only if you select this mode.](images/fault.png)

*The fault is enabled for this request only if you select this mode.*

![Three chunks have arrived. There is still no final time.](images/partial.png)

*Three chunks have arrived. There is still no final time.*

![Worker stopped after five chunks. The browser keeps the partial text visible.](images/interrupted.png)

*Worker stopped after five chunks. The browser keeps the partial text visible.*

This is a deliberate early return in [the worker](code/chat.py). It simulates the user experience of a broken stream without inducing an AWS service error. A real stream exception follows the error path. Switch back to **WebSocket streaming** and click **Regenerate** before reconnecting.

![A new request starts from the original prompt with zero prior turns.](images/retry.png)

*A new request starts from the original prompt with zero prior turns.*

![The new generation finished in nine chunks. It started over from the beginning.](images/complete.png)

*The new generation finished in nine chunks. It started over from the beginning.*

### 9. Trace the result back to AWS

Return to CloudShell and inspect the table. The command prints record types, expiration times, job states and message counts without dumping conversations.

```bash
python3 lab.py state
```

![Look for cancelled and interrupted jobs. Conversation messages belong to history items. Your rows will vary.](images/state.png)

*Look for cancelled and interrupted jobs. Conversation messages belong to history items. Your rows will vary.*

The application ignores expired entries on reads. Connections and history have a one-hour lifetime from their respective writes. DynamoDB TTL removes expired entries asynchronously. **New chat** creates a new session key and leaves previous history to expire.

```bash
python3 lab.py logs | tail -9
```

![The streaming comparison took 377 ms to first text inside Worker and 719 ms in the browser.](images/logs.png)

*The streaming comparison took 377 ms to first text inside Worker and 719 ms in the browser.*

Worker measures time until it starts sending the first chunk. The additional 342 ms include routing, invocation and delivery. The two clocks alone cannot tell you how much time each step took. If the logs are empty, wait for ingestion and retry.

Open **CloudWatch → Dashboards**, choose the dashboard named after your stack and select **1h**. Compare Router and Worker. A reconnect adds routing work even when no model runs. A handled interruption can appear as a successful Lambda invocation, so check the application status too.

![Invocations, errors and average duration for both functions. Metrics may lag behind the browser.](images/dashboard.png)

*Invocations, errors and average duration for both functions. Metrics may lag behind the browser.*

For a sampled request, open **CloudWatch → X-Ray traces → Traces** and filter by your Worker function name. Lambda active tracing covers the function execution. Use the browser timeline for message arrival times.

### 10. Clean up

Sign out of Wayline. In the original CloudShell directory, run the following commands and wait for **DELETE_COMPLETE**. The first command waits for deletion. The second reads the stack by its original ID.

```bash
python3 lab.py delete
python3 lab.py verify
```

![The stack and its resources were deleted. This capture shows the first lines of the verification.](images/clean.png)

*The stack and its resources were deleted. This capture shows the first lines of the verification.*

If deletion fails, inspect **CloudFormation → Events** before retrying. Keep the inventory until deletion succeeds. To run again, use a fresh clone in another directory. Metrics and traces age out under AWS retention policies.

## Troubleshooting

- **Connected with no IDs.** Inspect Router logs and the stage URL. Router and Worker need `execute-api:ManageConnections` for callbacks on the deployed stage.

- **Offline or ticket denied.** Open the exact Amplify URL, sign in again and check the HTTP JWT authorizer. Avoid sharing ticket URLs or tokens.

- **AccessDeniedException.** Check the Worker role, the US inference profile and organization policies for destination Regions. For guarded requests, check `bedrock:ApplyGuardrail` too.

## Exam tips · AIP-C01 · Skill 2.4.2

- Choose **ConverseStream** for a common message interface across supported models. **InvokeModelWithResponseStream** uses model-specific request and response formats.

- **SSE** is a good fit when the server pushes updates in one direction. Here the browser also sends cancellation commands on the same channel, which makes **WebSockets** useful.

- A reconnect can restore saved messages. It cannot resume model generation at an arbitrary token. Retrying starts another inference and can incur additional charges.

## Takeaways

The traveler could read earlier, change plans and recover the conversation. The design depends on three separate decisions. Stream the model output, choose a transport that supports the interaction, and commit only completed exchanges to memory. This teaching example assumes one active client per session. For production, enforce per-user budgets and concurrency limits, version the guardrail and apply mandatory policies on the server.

## References

[ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html) · [WebSocket callbacks](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api-connection-callback.html) · [JWT](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-jwt-authorizer.html) · [Guardrails](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_GuardrailStreamConfiguration.html) · [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/)
