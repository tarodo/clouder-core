# ── curation Lambda public page routes (ADR-0033) ──────────────────
# Append-only: reuses the curation Lambda integration + JWT authorizer
# defined in curation.tf.

locals {
  curation_public_page_routes = [
    "GET /admin/public-page",
    "PUT /admin/public-page",
    "POST /admin/public-page/preview",
    "POST /admin/public-page/publish",
    "GET /admin/public-page/lines",
    "PUT /admin/public-page/lines/{kind}/{id}",
    "PUT /playlists/{id}/episode",
    "DELETE /playlists/{id}/episode",
  ]
}

resource "aws_apigatewayv2_route" "curation_public_page" {
  for_each = toset(local.curation_public_page_routes)

  api_id    = aws_apigatewayv2_api.collector.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.curation.id}"

  authorization_type = "CUSTOM"
  authorizer_id      = aws_apigatewayv2_authorizer.jwt.id
}
