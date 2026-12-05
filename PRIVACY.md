# Privacy Policy

OpenAds MCP is open-source, self-hosted software. Each user runs their own copy
on their own computer or infrastructure. This policy describes how the software
handles data.

Last updated: 5 December 2026

## What data the software accesses

When you connect an advertising account (for example Amazon Ads), the software
reads data from **your own** advertising account only:

- Campaigns, ad groups, keywords and bids
- Search terms and performance metrics (impressions, clicks, spend, sales, orders)
- Account and profile identifiers needed to make API requests

It does not access customer personal information, payment details, or any
account other than the one you authorise.

## Where data is stored

- Data is stored only in a database **you** configure and control (for example a
  local SQLite file or your own PostgreSQL server).
- Reports are written only to a folder on your own machine.
- No data is sent to the authors of OpenAds MCP or to any third party. The
  software has no telemetry, analytics or tracking.

## Credentials

OAuth client credentials and refresh tokens are read from environment variables
or a local `.env` file on your machine. They are never committed to source
control, logged, or shared.

## How data is used

Data is used solely to show you reports and optimisation recommendations about
your own advertising, at your request. It is never sold, rented, shared or used
for any other purpose.

## AI assistants

If you connect OpenAds MCP to an AI assistant such as Claude, the data you ask
about is passed to that assistant in your conversation, under that assistant
provider's own privacy policy.

## Revoking access and deleting data

- Revoke the app's access at any time from your advertising platform account
  settings (for Amazon: Login with Amazon, "Apps and Services").
- Delete your local database and `reports` folder to remove all stored data.

## Contact

Questions or concerns: open an issue at
https://github.com/yashwp/openads-mcp/issues
