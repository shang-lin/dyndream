Dyndream is a program that manages dynamic DNS for users with a Dreamhost account.

Dyndream uses Dreamhost's API to update a DNS record with your dynamic IP address.
To use Dyndream, you need a Dreamhost account, a key for the Dreamhost API, a remote web
endpoint that returns your IP address in JSON format, and a computer where you can run
dyndream.py. I run dyndream.py hourly through a cron job on my Raspberry Pi.

Blog post: [https://shang-lin.com/blog/2017/03/16/Dynamic-DNS-with-Dreamhost](https://shang-lin.com/blog/2017/03/16/Dynamic-DNS-with-Dreamhost)

## Configuration

Create a `.dyndream` file in `$HOME` or next to `dyndream.py` (or pass its path as the
first argument):

```
API_KEY=your-api-key
DREAMHOST_URL=https://api.dreamhost.com
IP_URL=https://ipinfo.io
DYNAMIC_URL=home.example.com
# Optional: the domain hosted at Dreamhost. Defaults to the last two labels of
# DYNAMIC_URL; set it for domains like example.co.uk.
DNS_ZONE=example.com
# Optional: log to a file instead of stderr.
LOGFILE=/var/log/dyndream.log
```

Dyndream uses the DreamHost API v1 (https://developers.dreamhost.com). Create the API key in
the [API Keys dashboard](https://panel.dreamhost.com/?tree=api.dashboard) with the
`dns:read` and `dns:write` permissions. Keys from the legacy API do not work.
