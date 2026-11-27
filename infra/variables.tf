variable "region" {
  description = "AWS region. Must offer Lambda MicroVMs and Lambda durable functions."
  type        = string
  default     = "eu-central-1"
}

variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "ai-barista"
}

# ── budget ──────────────────────────────────────────────────────────────────
variable "budget_email" {
  description = "Where budget alerts go (30%, 60%, 90% and the 100% forecast)."
  type        = string
}

variable "budget_usd" {
  description = "Monthly AWS budget in USD. 10 USD stays under 10 EUR."
  type        = number
  default     = 10
}

# ── the AI ──────────────────────────────────────────────────────────────────
variable "model_id" {
  description = "Claude model for the Anthropic API. A small, fast model is plenty."
  type        = string
  default     = "claude-haiku-5-5"
}

variable "max_tokens" {
  description = "Max tokens per Claude answer (cost guard). order() is ~150-250 tokens."
  type        = number
  default     = 400
}

# ── limits for the evening (cost guards) ──────────────────────────────────────
variable "window_minutes" {
  description = "Length of the ordering window: the whole interactive part (orders, break, chaos round)."
  type        = number
  default     = 20
}

variable "orders_per_seat" {
  description = "Max orders per seat per window (3 tables x 30 seats x 2 = 60 per table). 0 = no per-table limit."
  type        = number
  default     = 2
}

variable "max_active_orders" {
  description = "Max orders using the AI or a VM at the same time."
  type        = number
  default     = 10
}

variable "vm_idle_seconds" {
  description = "A table's VM suspends after this many seconds without an order (minimum 60)."
  type        = number
  default     = 60
}

variable "vm_suspended_seconds" {
  description = "A suspended table VM is terminated after this many seconds."
  type        = number
  default     = 900
}

variable "egress_connector_arn" {
  description = "Your own egress connector for the table VMs. Empty = the no-internet connector from network.tf."
  type        = string
  default     = ""
}

variable "lambda_zip" {
  description = "Lambda package built by scripts/package_lambdas.sh."
  type        = string
  default     = "../build/functions.zip"
}
