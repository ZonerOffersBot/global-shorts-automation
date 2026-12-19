# YouTube upload setup (manual, unlisted only)

The upload workflow is deliberately manual and uploads as **unlisted**. It does not publish publicly or run on a schedule.

## 1. Enable the YouTube API

1. In Google Cloud Console, select the project used for this channel.
2. Enable **YouTube Data API v3**.
3. Configure the OAuth consent screen and create an OAuth client of type **Desktop app**.
4. Use the OAuth client for the Google account that owns or manages the target YouTube channel.

## 2. Create a refresh token

Complete the one-time OAuth authorization locally using the Desktop app client and the scope:

`https://www.googleapis.com/auth/youtube.upload`

Keep the resulting refresh token private. Never commit the client secret or refresh token to Git.

## 3. Add GitHub Actions secrets

Open repository **Settings → Secrets and variables → Actions → New repository secret** and add:

- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`

Do not paste credentials into issues, chat, workflow files, or repository files.

## 4. Test

1. Confirm the intended channel is selected by the Google account used for OAuth.
2. Open **Actions → Upload rendered Shorts (unlisted test) → Run workflow**.
3. Review the generated video on YouTube Studio while it is unlisted.
4. Check `state/uploaded.json` to confirm the upload ID was recorded.

The upload ledger is committed back to the repository to prevent a later run from uploading the same queue item again. Do not delete or manually reset it unless you intentionally want to permit re-uploads.

## Important limitations

- This workflow uploads only videos already represented by approved entries in `content/queue.json` and rendered by the existing renderer.
- It does not discover fresh topics or write new scripts.
- It does not publish publicly. Public publishing requires a separate explicit change and review.
- YouTube API quota, OAuth consent configuration, account permissions, and Google's API policies still apply.
- A successful upload is not a guarantee of monetization, reach, or virality.
