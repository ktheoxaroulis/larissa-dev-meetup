# Budget: e-mails at 30%, 60% and 90% of the limit, and when the forecast passes 100%.
# Notifications only: nothing is blocked automatically.
#
# Caveats:
#   - AWS cost data lags a few hours, so the budget is an early warning. The real
#     guards are the limits in variables.tf (tables, orders per seat, idle times).
#   - The budget covers the whole AWS account, not only this project.
#   - Claude API costs are billed by Anthropic, not AWS: set a spend limit
#     in the Anthropic Console too.

resource "aws_budgets_budget" "monthly" {
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [30, 60, 90]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_email]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_email]
  }
}
