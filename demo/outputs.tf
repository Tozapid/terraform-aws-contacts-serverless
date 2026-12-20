# The CI writes site_url into the summary of a deploy and the comment of a
# preview.
output "site_url" {
  description = "Address of the page."
  value       = "https://${aws_cloudfront_distribution.web.domain_name}"
}
