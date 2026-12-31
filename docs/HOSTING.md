# Hosting

| Address | Host | Role |
| --- | --- | --- |
| <https://runlumi.app/rerun/> | Cloudflare Worker `runlumi-rerun` | Official site. Every canonical, sitemap and social URL uses it. |
| <https://runlumi.github.io/rerun/> | GitHub Pages | Mirror. Each page links to its official address and names it as canonical. |

[`hosting.json`](../hosting.json) holds both addresses and [`wrangler.jsonc`](../wrangler.jsonc) the Worker routes. The Worker only serves static files. Its routes are more specific than the main runlumi.app site, so they take precedence for this path.

The status page stays `noindex` on both hosts until the owner declares M1 (see [SEO and GEO rules](SEO-GEO.md)).

## Deployment

A push to `main` runs [`pages.yml`](../.github/workflows/pages.yml):

1. Test and build once, for the official address.
2. Deploy that build to Cloudflare, then compare the live pages with it.
3. Publish the mirror, made from the same build. It waits for step 2, so it never links to a page that is not live.
4. Tell IndexNow about changed official pages.

Pull requests never deploy. The job needs two repository secrets and fails with a clear message without them:

- `CLOUDFLARE_API_TOKEN`: a token limited to the RunLumi account and the `runlumi.app` zone, with **Workers Scripts: Edit** and **Workers Routes: Edit**.
- `CLOUDFLARE_ACCOUNT_ID`: the RunLumi account ID.

Wrangler is locked in [`.github/wrangler/`](../.github/wrangler/package.json).

## Check locally

After a build for the official address:

```sh
node scripts/hosting.mjs worker _site .hosting/worker
node scripts/hosting.mjs mirror _site .hosting/mirror
node scripts/hosting.mjs verify _site
```

The first two write only to `.hosting/`. The last compares the live site with the build.

## Roll back

Revert the change on `main`, which redeploys both hosts. In an emergency, select an earlier version of `runlumi-rerun` in the Cloudflare dashboard, then revert.

## Search engines

Crawlers read only <https://runlumi.app/robots.txt>, which belongs to the main runlumi.app site. A `robots.txt` under this path has no effect.
