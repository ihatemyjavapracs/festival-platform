locals {
  frontend_dir = "${path.module}/../frontend"

  # config.js is generated below from live resource values; never read it from disk.
  frontend_files = setsubtract(fileset(local.frontend_dir, "**"), ["config.js"])

  mime_types = {
    html = "text/html; charset=utf-8"
    css  = "text/css; charset=utf-8"
    js   = "application/javascript; charset=utf-8"
    svg  = "image/svg+xml"
    png  = "image/png"
    ico  = "image/x-icon"
    json = "application/json"
  }
}

resource "aws_s3_object" "frontend" {
  for_each = local.frontend_files

  bucket        = aws_s3_bucket.site.id
  key           = each.value
  source        = "${local.frontend_dir}/${each.value}"
  etag          = filemd5("${local.frontend_dir}/${each.value}")
  content_type  = lookup(local.mime_types, reverse(split(".", each.value))[0], "application/octet-stream")
  cache_control = "public, max-age=300"
}

# Runtime settings for the browser code, generated from the deployed resources.
resource "aws_s3_object" "config" {
  bucket        = aws_s3_bucket.site.id
  key           = "config.js"
  content_type  = "application/javascript; charset=utf-8"
  cache_control = "no-cache"
  content = "window.APP_CONFIG = ${jsonencode({
    apiUrl      = aws_apigatewayv2_api.main.api_endpoint
    region      = var.aws_region
    clientId    = aws_cognito_user_pool_client.web.id
    categories  = var.categories
    eventName   = var.event_name
    maxUploadMb = var.max_upload_mb
  })};\n"
}
