/**
 * The GraphQL operations behind the Expression editor dialog. Parse and print are identical to the
 * MCP's `parse-sigmarail-expression.graphql` and `print-sigmarail-expression.graphql`; complete
 * serves Studio's suggestions only. Kept free of imports so the e2e driver uses the same strings
 * as Studio.
 */

export const PARSE_EXPRESSION_QUERY = `query ParseSigmaRailExpression($tenantId: ID!, $text: String!, $site: String!, $document: GenericScalar!) {
  sigmarailExpressionParse(tenantId: $tenantId, text: $text, site: $site, document: $document)
}`;

export const PRINT_EXPRESSION_QUERY = `query PrintSigmaRailExpression($tenantId: ID!, $expression: GenericScalar!) {
  sigmarailExpressionPrint(tenantId: $tenantId, expression: $expression)
}`;


export const COMPLETE_EXPRESSION_QUERY = `query CompleteSigmaRailExpression($tenantId: ID!, $text: String!, $caret: Int!, $site: String!, $document: GenericScalar!) {
  sigmarailExpressionComplete(tenantId: $tenantId, text: $text, caret: $caret, site: $site, document: $document)
}`;
