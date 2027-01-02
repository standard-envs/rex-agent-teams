# The orchestrator's questions in Slack

When the orchestrator is blocked on you, it can ask you in Slack, on your phone too, and the two of you talk in the thread. Each team brings its own bot, in a `slack` tab beside its seats, so it works wherever the team runs. One Slack app serves all your teams: each posts under its own name.

## Set up (once)

1. In Slack, make a channel for the questions.
2. At [api.slack.com/apps](https://api.slack.com/apps), choose **Create New App**, **From a manifest**, and paste:

   ```json
   {"display_information": {"name": "Lanes"},
    "features": {"bot_user": {"display_name": "Lanes", "always_online": true}},
    "oauth_config": {"scopes": {"bot": ["chat:write", "chat:write.customize", "channels:history", "channels:read", "groups:history", "groups:read"]}}}
   ```

3. Install it to your workspace, and type `/invite @Lanes` in the channel. It posts in the one channel it is in.
4. Set its **Bot User OAuth Token** (`xoxb-...`, under **OAuth & Permissions**) and your member ID (in your Slack profile, **Copy member ID**):

| Team | Where | Names |
|---|---|---|
| A lane, wherever it runs | `docker-sandbox-environments/.env` on your Mac | `LANE_SLACK_TOKEN`, `LANE_SLACK_USER` |
| A team on this Mac whose record is in Postgres | the shell profile, as `export NAME=...` | `TEAM_SLACK_TOKEN`, `TEAM_SLACK_USER` |

5. Two kinds of lane keep the token elsewhere. Send it there once, and again when it changes, from `docker-sandbox-environments/`:

| Lane | Command on your Mac |
|---|---|
| On the [sandbox service](../docker-sandbox-environments/README.md#sandbox-service) (`LANE_CLOUD=se`) | `bash -c '. ./.env; printf %s "$LANE_SLACK_TOKEN"' \| se sandbox secret set-custom --env TEAM_SLACK_TOKEN --host slack.com` |
| On Docker's `sbx`, its cloud or a machine of yours | `./secrets` |

A lane gets its bot when it starts, so one that is already running needs a new launch. No agent in a lane can read the token: the lane has a made-up one, and the real one is added on the way to `slack.com`. In a plain Docker lane that happens [beside it](../docker-sandbox-environments/docs/own-machine.md#plain-docker-containers), only on the four calls the bot makes. On a Mac every program you start can read what your shell profile exports.

The server's team and runs that keep their record in files do not have it.

## How it goes

1. The orchestrator puts its question on the board, as it does without Slack: `board block <ticket> "<question>" --human`. A question it works on past (`--keep`) and another seat's question stay on the board, so its instructions have it ask those itself. Before a lane ends, it asks every decision still open and waits five hours for you.
2. The ticket gets one thread, which starts with the question and a mention of you.
3. You reply in the thread. The reply is your comment on that ticket, as if you had typed it on [the board](mac.md#the-board-and-comments), and the seat it concerns is told. The thread says so for your first reply, and later only when something went wrong. An attachment stays in Slack.
4. What the orchestrator then writes on the ticket goes in the thread as it writes it: a comment, a note, why it reopened or closed the ticket. Its next question there mentions you again.

While there is talk in a thread the bot looks for your replies every 2 seconds. After 10 quiet minutes it looks every 10, so the first reply after a break can take that long. Slack can push messages instead, but gives each one to any one of an app's open connections, and here every team has its own.

Nobody else's reply is passed on, and a message outside a thread goes nowhere.

The `slack` tab prints what it passes on each way and each call that failed, which it tries again. If you closed the tab, start the team again as you did: seats that are open are left alone.
