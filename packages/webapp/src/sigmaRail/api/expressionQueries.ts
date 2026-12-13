/**
 * The two GraphQL operations behind the Expression editor dialog, identical to the MCP's
 * `parse-sigmarail-expression.graphql` and `print-sigmarail-expression.graphql`. Kept free of
 * imports so the e2e driver uses the same strings as Studio.
 */

export const PARSE_EXPRESSION_QUERY = `query ParseSigmaRailExpression($tenantId: ID!, $text: String!, $site: String!, $document: GenericScalar!) {
  sigmarailExpressionParse(tenantId: $tenantId, text: $text, site: $site, document: $document)
}`;

export const PRINT_EXPRESSION_QUERY = `query PrintSigmaRailExpression($tenantId: ID!, $expression: GenericScalar!) {
  sigmarailExpressionPrint(tenantId: $tenantId, expression: $expression)
}`;
