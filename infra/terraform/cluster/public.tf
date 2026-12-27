# The public demo: only with `make cloud-public`. Visitor -> CloudFront (HTTPS) -> port 30080 of the node -> public page.
# CloudFront brings the certificate and a fixed name for free, so there is no domain, no load balancer and no open web port.
variable "public" {
  description = "Open the demo page to the internet, and stop the node every night instead of deleting it after 8 hours."
  type        = bool
  default     = false
}

locals {
  open_hour  = 10 # India time. Longer hours use more credits
  close_hour = 22
  last_day   = "2027-03-07T00:00:00Z" # the AWS Free plan ends on 8 March 2027: don't start the node after this
  page_port  = 30080                  # public.nodePort in charts/demo-app/values.yaml
}

# ---- Network: a fixed address, and one port that only CloudFront may use ----
resource "aws_eip" "page" {
  count      = var.public ? 1 : 0
  domain     = "vpc"
  tags       = { Name = "self-heal" }
  depends_on = [aws_internet_gateway.main]
}

resource "aws_eip_association" "page" {
  count         = var.public ? 1 : 0
  allocation_id = aws_eip.page[0].id
  instance_id   = aws_instance.node.id
}

data "aws_ec2_managed_prefix_list" "cloudfront" {
  count = var.public ? 1 : 0
  name  = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_vpc_security_group_ingress_rule" "cloudfront" {
  count             = var.public ? 1 : 0
  security_group_id = aws_security_group.node.id
  description       = "Public demo page, from CloudFront only"
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront[0].id
  ip_protocol       = "tcp"
  from_port         = local.page_port
  to_port           = local.page_port
}

# ---- CloudFront ----
# Outside opening hours the node is off, and visitors would get a bare 504. closed.js answers them instead.
resource "aws_cloudfront_function" "hours" {
  count   = var.public ? 1 : 0
  name    = "self-heal-opening-hours"
  runtime = "cloudfront-js-2.0"
  code    = templatefile("${path.module}/closed.js", { open = local.open_hour, close = local.close_hour })
}

data "aws_cloudfront_cache_policy" "none" {
  count = var.public ? 1 : 0
  name  = "Managed-CachingDisabled" # the page is live data
}

resource "aws_cloudfront_distribution" "page" {
  count       = var.public ? 1 : 0
  enabled     = true
  comment     = "self-heal public demo"
  price_class = "PriceClass_200" # includes India

  origin {
    origin_id   = "node"
    domain_name = aws_eip.page[0].public_dns
    custom_origin_config {
      http_port              = local.page_port
      https_port             = 443
      origin_protocol_policy = "http-only" # nothing secret on this stretch: a public page without logins
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id       = "node"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"] # the only set that has POST
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = data.aws_cloudfront_cache_policy.none[0].id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.hours[0].arn
    }
  }

  restrictions {
    geo_restriction { restriction_type = "none" }
  }

  viewer_certificate { cloudfront_default_certificate = true }
}

# ---- Opening hours: a stopped node costs only its disk and address ----
resource "aws_iam_role" "hours" {
  count = var.public ? 1 : 0
  name  = "self-heal-hours"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "scheduler.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "hours" {
  count = var.public ? 1 : 0
  name  = "start-stop-the-node"
  role  = aws_iam_role.hours[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["ec2:StartInstances", "ec2:StopInstances"]
      Resource = aws_instance.node.arn
    }]
  })
}

resource "aws_scheduler_schedule" "hours" {
  for_each                     = var.public ? { start = local.open_hour, stop = local.close_hour } : {}
  name                         = "self-heal-${each.key}"
  schedule_expression          = "cron(0 ${each.value} * * ? *)"
  schedule_expression_timezone = "Asia/Kolkata"
  end_date                     = each.key == "start" ? local.last_day : null # stopping never ends
  flexible_time_window { mode = "OFF" }
  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ec2:${each.key}Instances"
    role_arn = aws_iam_role.hours[0].arn
    input    = jsonencode({ InstanceIds = [aws_instance.node.id] })
  }
}

output "url" {
  value = var.public ? "https://${aws_cloudfront_distribution.page[0].domain_name}" : "not public"
}
