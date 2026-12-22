// Caddy with the Cloudflare DNS plugin and nothing else.
// install.ps1 builds this; see the comment there for why.
package main

import (
	caddycmd "github.com/caddyserver/caddy/v2/cmd"

	_ "github.com/caddy-dns/cloudflare"
	_ "github.com/caddyserver/caddy/v2/modules/standard"
)

func main() { caddycmd.Main() }
