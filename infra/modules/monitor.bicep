// Where logs and traces go, and who is told when something needs a person.

param name string
param location string
param tags object
param alertEmail string

@description('US dollars, or the currency of the subscription, for everything in this resource group and month.')
@minValue(1)
param monthlyBudget int

@description('First day of the month in which the budget starts.')
param budgetStart string

@description('Without a refreshed graph for this long, somebody is told. In ISO 8601.')
param longestSilence string = 'PT6H'

resource workspace 'Microsoft.OperationalInsights/workspaces@2026-03-01' = {
  name: '${name}-logs'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: 1 }
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${name}-traces'
  location: location
  tags: tags
  kind: 'web'
  properties: { Application_Type: 'web', WorkspaceResourceId: workspace.id }
}

resource people 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: '${name}-people'
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'cust-graph'
    enabled: true
    emailReceivers: [{ name: 'team', emailAddress: alertEmail, useCommonAlertSchema: true }]
  }
}

// Watching for the good news also notices a job that never ran, which no error message would tell.
resource stale 'Microsoft.Insights/scheduledQueryRules@2026-03-01' = {
  name: '${name}-stale'
  location: location
  tags: tags
  properties: {
    displayName: 'The customer graph is not being refreshed'
    description: 'First step: runbook, "The graph is stale".'
    severity: 2
    enabled: true
    evaluationFrequency: 'PT1H'
    windowSize: longestSilence
    scopes: [workspace.id]
    // The table exists only after the first line was written to it.
    skipQueryValidation: true
    criteria: {
      allOf: [
        {
          query: 'ContainerAppConsoleLogs | where Log has "refresh finished" and Log has \'"failed": {}\''
          timeAggregation: 'Count'
          operator: 'LessThan'
          threshold: 1
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    actions: { actionGroups: [people.id] }
  }
}

resource failures 'Microsoft.Insights/scheduledQueryRules@2026-03-01' = {
  name: '${name}-failures'
  location: location
  tags: tags
  properties: {
    displayName: 'People cannot get answers from the customer graph'
    description: 'First step: runbook, "Questions fail".'
    severity: 2
    enabled: true
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    scopes: [workspace.id]
    skipQueryValidation: true
    criteria: {
      allOf: [
        {
          query: 'ContainerAppConsoleLogs | where Log has \'"level": "ERROR"\''
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 5
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    actions: { actionGroups: [people.id] }
  }
}

resource budget 'Microsoft.Consumption/budgets@2026-06-01' = {
  name: '${name}-budget'
  properties: {
    category: 'Cost'
    amount: monthlyBudget
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStart }
    notifications: {
      spent: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 80
        thresholdType: 'Actual'
        contactEmails: [alertEmail]
      }
      expected: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 100
        thresholdType: 'Forecasted'
        contactEmails: [alertEmail]
      }
    }
  }
}

output workspaceId string = workspace.id
@secure()
output tracesConnection string = insights.properties.ConnectionString
