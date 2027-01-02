/* eslint-disable */
import { TypedDocumentNode as DocumentNode } from '@graphql-typed-document-node/core';
export type Maybe<T> = T | null;
export type InputMaybe<T> = Maybe<T>;
export type Exact<T extends { [key: string]: unknown }> = { [K in keyof T]: T[K] };
export type MakeOptional<T, K extends keyof T> = Omit<T, K> & { [SubKey in K]?: Maybe<T[SubKey]> };
export type MakeMaybe<T, K extends keyof T> = Omit<T, K> & { [SubKey in K]: Maybe<T[SubKey]> };
export type MakeEmpty<T extends { [key: string]: unknown }, K extends keyof T> = { [_ in K]?: never };
export type Incremental<T> = T | { [P in keyof T]?: P extends ' $fragmentName' | '__typename' ? T[P] : never };
/** All built-in and custom scalars, mapped to their actual values */
export type Scalars = {
  ID: { input: string; output: string; }
  String: { input: string; output: string; }
  Boolean: { input: boolean; output: boolean; }
  Int: { input: number; output: number; }
  Float: { input: number; output: number; }
  /**
   * The `BigInt` scalar type represents non-fractional whole numeric values.
   * `BigInt` is not constrained to 32-bit like the `Int` type and thus is a less
   * compatible type.
   */
  BigInt: { input: any; output: any; }
  /**
   * A date-time string at UTC, such as 2007-12-03T10:15:30Z,
   *     compliant with the 'date-time' format outlined in section 5.6 of
   *     the RFC 3339 profile of the ISO 8601 standard for representation
   *     of dates and times using the Gregorian calendar.
   */
  DateTime: { input: any; output: any; }
  /** The `Decimal` scalar type represents a python Decimal. */
  Decimal: { input: any; output: any; }
  /** The 'Dimension' type represents dimensions as whole numeric values between `1` and `4000`. */
  Dimension: { input: any; output: any; }
  /**
   * The `GenericScalar` scalar type represents a generic
   * GraphQL scalar value that could be:
   * String, Boolean, Int, Float, List or Object.
   */
  GenericScalar: { input: any; output: any; }
  /** The 'HexColor' type represents color in `rgb:ffffff` string format. */
  HexColor: { input: any; output: any; }
  /**
   * Allows use of a JSON String for input / output from the GraphQL schema.
   *
   * Use of this type is *not recommended* as you lose the benefits of having a defined, static
   * schema (one of the key benefits of GraphQL).
   */
  JSONString: { input: any; output: any; }
  /** The 'Quality' type represents quality as whole numeric values between `1` and `100`. */
  Quality: { input: any; output: any; }
  /**
   * Create scalar that ignores normal serialization/deserialization, since
   * that will be handled by the multipart request spec
   */
  Upload: { input: any; output: any; }
};

export type AcceptTenantInvitationMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['String']['input'];
  /** Token */
  token: Scalars['String']['input'];
};

export type AcceptTenantInvitationMutationPayload = {
  __typename?: 'AcceptTenantInvitationMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Connection class for paginated ActionLog lists. */
export type ActionLogConnection = {
  __typename?: 'ActionLogConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<ActionLogEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
  totalCount?: Maybe<Scalars['Int']['output']>;
};

/** A Relay edge containing a `ActionLog` and its cursor. */
export type ActionLogEdge = {
  __typename?: 'ActionLogEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<ActionLogType>;
};

/** GraphQL type for ActionLogExport model. */
export type ActionLogExportType = Node & {
  __typename?: 'ActionLogExportType';
  celeryTaskId: Scalars['String']['output'];
  completedAt?: Maybe<Scalars['DateTime']['output']>;
  createdAt: Scalars['DateTime']['output'];
  downloadUrl?: Maybe<Scalars['String']['output']>;
  errorMessage: Scalars['String']['output'];
  /** Path to the generated file in storage */
  filePath: Scalars['String']['output'];
  /** Size of the generated file in bytes */
  fileSize?: Maybe<Scalars['BigInt']['output']>;
  filters?: Maybe<Scalars['GenericScalar']['output']>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Number of logs in the export */
  logCount?: Maybe<Scalars['Int']['output']>;
  requestedBy: CurrentUserType;
  startedAt?: Maybe<Scalars['DateTime']['output']>;
  status: MultitenancyActionLogExportStatusChoices;
  tenant: TenantType;
  updatedAt: Scalars['DateTime']['output'];
};

/** GraphQL type for ActionLog model - audit trail of actions. */
export type ActionLogType = Node & {
  __typename?: 'ActionLogType';
  /** Type of action performed */
  actionType: MultitenancyActionLogActionTypeChoices;
  /** Email of the actor (stored for historical reference) */
  actorEmail: Scalars['String']['output'];
  /** Type of actor that performed the action */
  actorType: MultitenancyActionLogActorTypeChoices;
  /** User who performed the action (null for system actions) */
  actorUser?: Maybe<CurrentUserType>;
  changes?: Maybe<Scalars['GenericScalar']['output']>;
  createdAt: Scalars['DateTime']['output'];
  /** ID of the affected entity */
  entityId: Scalars['String']['output'];
  /** Human-readable name of the entity for display */
  entityName: Scalars['String']['output'];
  /** Type of entity affected (e.g., client, project, user) */
  entityType: Scalars['String']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  metadata?: Maybe<Scalars['GenericScalar']['output']>;
  tenant: TenantType;
  updatedAt: Scalars['DateTime']['output'];
};

export type ActivateSsoConnectionMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

/** Activate an SSO connection. */
export type ActivateSsoConnectionMutationPayload = {
  __typename?: 'ActivateSSOConnectionMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  id?: Maybe<Scalars['String']['output']>;
  ssoConnection?: Maybe<SsoConnectionType>;
  tenantId?: Maybe<Scalars['String']['output']>;
};

/** Event sent during AI chat streaming. */
export type AiChatEventType = {
  __typename?: 'AiChatEventType';
  conversationId?: Maybe<Scalars['String']['output']>;
  eventType: Scalars['String']['output'];
  hasData?: Maybe<Scalars['Boolean']['output']>;
  message?: Maybe<Scalars['String']['output']>;
  success?: Maybe<Scalars['Boolean']['output']>;
  text?: Maybe<Scalars['String']['output']>;
  toolDisplayName?: Maybe<Scalars['String']['output']>;
  toolName?: Maybe<Scalars['String']['output']>;
  toolsUsed?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
};

/**
 * GraphQL subscription for AI chat streaming.
 * Receives events as the AI processes messages.
 */
export type AiChatSubscription = {
  __typename?: 'AiChatSubscription';
  event?: Maybe<AiChatEventType>;
};

export type ApiMutation = {
  __typename?: 'ApiMutation';
  acceptTenantInvitation?: Maybe<AcceptTenantInvitationMutationPayload>;
  /** Activate an SSO connection. */
  activateSsoConnection?: Maybe<ActivateSsoConnectionMutationPayload>;
  /**
   * Assign one or more organization roles to a member.
   *
   * SECURITY:
   * - Requires 'members.roles.edit' permission
   * - Only owners can assign the Owner role
   * - Users can only assign roles with permissions they themselves have
   * - Users cannot remove their own owner role if they're the last owner
   */
  assignRolesToMember?: Maybe<AssignRolesToMemberMutation>;
  /** Block a device. */
  blockDevice?: Maybe<BlockDeviceMutation>;
  cancelActiveSubscription?: Maybe<CancelActiveSubscriptionMutationPayload>;
  changeActiveSubscription?: Maybe<ChangeActiveSubscriptionMutationPayload>;
  changePassword?: Maybe<ChangePasswordMutationPayload>;
  confirm?: Maybe<ConfirmEmailMutationPayload>;
  createCrudDemoItem?: Maybe<CreateCrudDemoItemMutationPayload>;
  createDocumentDemoItem?: Maybe<CreateDocumentDemoItemMutationPayload>;
  createFavoriteContentfulDemoItem?: Maybe<CreateFavoriteContentfulDemoItemMutationPayload>;
  /**
   * Create a new custom organization role.
   *
   * SECURITY:
   * - Requires 'org.roles.manage' permission
   * - Users can only create roles with permissions they themselves have (except owners)
   */
  createOrganizationRole?: Maybe<CreateOrganizationRoleMutation>;
  createPaymentIntent?: Maybe<CreatePaymentIntentMutationPayload>;
  /** Create a new SCIM token. */
  createScimToken?: Maybe<CreateScimTokenMutationPayload>;
  createSetupIntent?: Maybe<CreateSetupIntentMutationPayload>;
  /** Create a new SSO connection. */
  createSsoConnection?: Maybe<CreateSsoConnectionMutationPayload>;
  createTenant?: Maybe<CreateTenantMutationPayload>;
  createTenantInvitation?: Maybe<CreateTenantInvitationMutationPayload>;
  /** Deactivate an SSO connection. Requires tenantId for tenant context. */
  deactivateSsoConnection?: Maybe<DeactivateSsoConnectionMutation>;
  declineTenantInvitation?: Maybe<DeclineTenantInvitationMutationPayload>;
  /** Delete a backup record and its file. */
  deleteBackup?: Maybe<DeleteBackupMutation>;
  deleteCrudDemoItem?: Maybe<DeleteCrudDemoItemMutationPayload>;
  deleteDocumentDemoItem?: Maybe<DeleteDocumentDemoItemMutationPayload>;
  deleteFavoriteContentfulDemoItem?: Maybe<DeleteFavoriteContentfulDemoItemMutationPayload>;
  /**
   * Delete an organization role.
   *
   * If there are members with this role, a replacement_role_id must be provided.
   *
   * SECURITY:
   * - Requires 'org.roles.manage' permission
   * - Cannot delete system roles (Owner, Admin, Member)
   */
  deleteOrganizationRole?: Maybe<DeleteOrganizationRoleMutation>;
  /** Delete a passkey. */
  deletePasskey?: Maybe<DeletePasskeyMutationPayload>;
  deletePaymentMethod?: Maybe<DeletePaymentMethodMutationPayload>;
  /** Delete an SSO connection. Requires tenantId in input for tenant context. */
  deleteSsoConnection?: Maybe<DeleteSsoConnectionMutationPayload>;
  /** Mutation to delete a tenant from the system. */
  deleteTenant?: Maybe<DeleteTenantMutationPayload>;
  /**
   * Delete/remove a member from the organization.
   *
   * SECURITY:
   * - Requires 'members.remove' permission to remove other members
   * - Users can always remove themselves (leave organization)
   * - Only owners can remove other owners
   * - Cannot remove the last owner
   */
  deleteTenantMembership?: Maybe<DeleteTenantMembershipMutationPayload>;
  /** Delete a passkey as tenant admin (for any tenant member). Requires tenantId for tenant context. */
  deleteTenantPasskey?: Maybe<DeleteTenantPasskeyMutation>;
  disableOtp?: Maybe<DisableOtpMutationPayload>;
  /** Download a backup file with decryption applied in-memory. */
  downloadBackupDecrypted?: Maybe<DownloadBackupDecryptedMutation>;
  /**
   * Mutation to trigger an async export of action logs.
   *
   * Creates an export job that processes in the background.
   * User receives a notification when the export is ready.
   */
  exportActionLogs?: Maybe<ExportActionLogsMutation>;
  generateOtp?: Maybe<GenerateOtpMutationPayload>;
  generateSaasIdeas?: Maybe<GenerateSaasIdeasMutationPayload>;
  markReadAllNotifications?: Maybe<MarkReadAllNotificationsMutationPayload>;
  passwordReset?: Maybe<PasswordResetMutationPayload>;
  passwordResetConfirm?: Maybe<PasswordResetConfirmationMutationPayload>;
  /** Publish translations for a locale to S3/CDN. */
  publishTranslations?: Maybe<PublishTranslationsMutationPayload>;
  /**
   * Remove a specific role from a member.
   *
   * SECURITY:
   * - Requires 'members.roles.edit' permission
   * - Only owners can remove the Owner role
   * - Cannot remove the last owner's owner role
   * - Non-owners cannot modify owner memberships
   */
  removeRoleFromMember?: Maybe<RemoveRoleFromMemberMutation>;
  /** Rename a passkey. */
  renamePasskey?: Maybe<RenamePasskeyMutation>;
  resendTenantInvitation?: Maybe<ResendTenantInvitationMutationPayload>;
  /** Trigger a backup restoration for a tenant. */
  restoreBackup?: Maybe<RestoreBackupMutation>;
  /** Revoke all SSO sessions for the current user except the current session. */
  revokeAllSessions?: Maybe<RevokeAllSessionsMutation>;
  /** Revoke a SCIM token. Requires tenantId for tenant context. */
  revokeScimToken?: Maybe<RevokeScimTokenMutation>;
  /** Revoke an SSO session. */
  revokeSession?: Maybe<RevokeSessionMutation>;
  /** Rollback to a previous translation version. */
  rollbackTranslations?: Maybe<RollbackTranslationsMutationPayload>;
  /**
   * Mutation to send a message to the AI assistant.
   * The response is streamed via the AiChatSubscription.
   */
  sendAiMessage?: Maybe<SendAiMessageMutation>;
  /** Cancel a pending or running backtest owned by the active tenant. This stops that backtest job; it does not affect live deployments or broker orders. */
  sigmarailCancelBacktest?: Maybe<Scalars['GenericScalar']['output']>;
  /** Apply edit operations, addressed by rule ID, to a saved version 3 strategy in one step. expectedHash is the irContentHash you read; on code conflict, re-read the strategy and retry. Returns the new irContentHash, the touched items, diagnostics, runnable, requirements and rule descriptions. Requirements are [{id, met, paths}], as in ValidateSigmaRailStrategy: they never block an edit or a run, and their texts are in GetSigmaRailStrategyAuthoring. An empty requirements list means the strategy was not checked for them, never that it meets them all. */
  sigmarailEditStrategy?: Maybe<Scalars['GenericScalar']['output']>;
  /** The workspace's owner overrides one rejection from a Validator review, with a reason (ADR 0037 rule 4). A Studio action only: no MCP tool calls it. */
  sigmarailOverrideValidatorRejection?: Maybe<Scalars['GenericScalar']['output']>;
  /** Record a tenant-owned research verdict for a successfully completed backtest. Allowed decisions are retain, revise, discard, and defer. This records a review decision only; it does not change strategies, launch jobs, or place trades. */
  sigmarailRecordExperimentDecision?: Maybe<Scalars['GenericScalar']['output']>;
  /** Record Risk's sign-off on one strategy version (ADR 0036): irId and contentHash, a saved revision of the strategy with no diagnostics. limits are the approved limits as named numbers, such as {max_drawdown_pct: 20, max_position_weight: 0.1}; label is the declared agent or session. Sign off before running: a run counts as evidence only if a sign-off stood on its version when it was admitted, and a later sign-off never upgrades a run. Records only; it never promotes or trades. */
  sigmarailRecordRiskSignOff?: Maybe<Scalars['GenericScalar']['output']>;
  /** Record a Validator review's decision on one strategy version (ADR 0037): accept or reject, the runs of that version the reviewer reproduced or examined (runIds), and, for a rejection, one or more reasons. A paper start needs a Validator review that accepted the version or, if any review rejected it, the workspace owner's override of each rejection; a later accept doesn't clear a rejection. Records only; it never promotes or trades. */
  sigmarailRecordValidatorDecision?: Maybe<Scalars['GenericScalar']['output']>;
  /** Ask for a version 3 paper deployment to start, stop, or stop and liquidate (ADR 0100). action is start, stop or stop_and_liquidate. This records the request on the deployment; the paper runner starts or stops its LEAN container, and the deployment's runnerStatus says what it did. To start a new deployment pass irId, approvalRunId (a finished backtest of that strategy), startingCash (US dollars, a number above zero in digits, without commas) and accountType (cash or margin): the simulated account it trades (ADR 0150). Neither has a default; a start without one is refused (cash_missing, account_type_missing), and so is one that can't be used (cash_not_positive, account_type_not_supported). It needs no account at a broker. The deployment runs the approval run's stored document. To start or stop an existing one pass deploymentId; its starting cash and account type can't be changed, so stating others is refused (account_mismatch). A start passes the promotion gate on the approval run first; you must be allowed to run the strategy; any member may stop. At most 2 deployments hold a slot at once: one holds a slot from its start request until a stop request, or until the runner reports it ended; stopping one frees its slot, and starting an ended one takes a slot again. A deployment registered without its starting cash or account type takes both on its first start. stop sells nothing, and the cash, positions and open orders are saved. While it is stopped nothing fills, so its stops don't sell either; started again, it goes on from the saved account, and an open order whose time passed expires. stop_and_liquidate cancels the waiting orders and protective stops, sells every position at the next minute's price of a regular session, and then stops; runner_status says when it is done, and whether everything was sold. A start of a deployment with a pending stop_and_liquidate cancels that sale, so it is refused (sale_pending) unless cancelPendingSale is true; the result's cancelled_sale says whether it did. Paper only: no real money. A refusal returns ok false, a code, message (the plain sentence to show a person, as Studio does) and detail (the technical reason). A start's promotion_gate answer carries checks: once the run's own checks pass, for a paper start, one entry per approval area in the order validator, costs, each {area, title, passed, code, message, next, actor, recorded} (code, next and actor null when it passes; title, message and next are words to show, never to match). actor is who takes the next step: validator_review or you. recorded is {at, by} for the Validator review decision or owner override that stands on the version, or null. code is the first failing check's; checks is empty when a check on the run itself refused first (ADR 0103). */
  sigmarailRequestDeployment?: Maybe<Scalars['GenericScalar']['output']>;
  /** Save a private screen in the workspace. spec is a version 3 query with no parameters or definitions, the same object as a strategy's Universe query, and its fields' order is the screen's column order. A spec that doesn't check is refused with code invalid_universe_query and the checker's diagnostics, and nothing is saved. */
  sigmarailSaveScreen?: Maybe<Scalars['GenericScalar']['output']>;
  /** Save a whole version 3 strategy document ({kind: sigmarail.strategy, version: 3}), passed as pipelineDocument, in the active tenant. Saving an existing strategy requires expectedHash, the irContentHash you read; a new irId needs none. An incomplete document is saved and returned with its diagnostics and runnable: false; only a broken outline is refused. Writes AppTension PostgreSQL; never launches a backtest or trades. Prefer sigmarailEditStrategy for changes. irId is your choice: 1 to 255 characters after trimming, no slash, naming one strategy across all tenants; keep it for every revision. The result also lists requirements: [{id, met, paths}], as ValidateSigmaRailStrategy does. They never block a save or a run; their texts are in GetSigmaRailStrategyAuthoring. An empty requirements list means the strategy was not checked for them, never that it meets them all. */
  sigmarailSaveStrategy?: Maybe<Scalars['GenericScalar']['output']>;
  /** Submit an asynchronous historical backtest for a saved, tenant-owned strategy. Requires a stable idempotencyKey, explicit date bounds and explicit costAssumptions: either {commission_per_share, commission_minimum, slippage_bps} (all numbers >= 0; there are no defaults; unknown keys are rejected), or, for a version 3 strategy, {schema_version: 2, max_fill_quantity, slippage_bps, commission, fees}, four expressions evaluated per fill over fill.* (side, opens, order_type, session, ordered_quantity; then quantity, price, notional; then fill_price), row.* screener fields and literals (ADR 0046). Each must give a known number >= 0 and slippage at most 1000 bps, or the run fails. A capped fill's rest expires (order.last_status partial). Costs are reported as the run's effective cost model, with per-term totals. outOfSamplePeriod is recorded as experiment metadata only and does not create a second run. A version 3 strategy also requires initialCash and benchmark (ADR 0007: no defaults). Inspect the resulting run before conclusions. */
  sigmarailSubmitBacktest?: Maybe<Scalars['GenericScalar']['output']>;
  /** Withdraw a Risk sign-off with a reason (ADR 0036 rule 2): a new record naming it; nothing is edited. Runs admitted under it stay evidence. Paper trading doesn't need a sign-off, so a withdrawal neither blocks a paper start nor warns on a running paper deployment. */
  sigmarailWithdrawRiskSignOff?: Maybe<Scalars['GenericScalar']['output']>;
  signUp?: Maybe<SingUpMutationPayload>;
  /** Sync translation keys from master JSON. */
  syncTranslationKeys?: Maybe<SyncTranslationKeysMutationPayload>;
  /** Test an SSO connection configuration. Requires tenantId for tenant context. */
  testSsoConnection?: Maybe<TestSsoConnectionMutation>;
  tokenAuth?: Maybe<ObtainTokenMutationPayload>;
  /** Manually trigger a backup for a tenant. */
  triggerBackup?: Maybe<TriggerBackupMutation>;
  /** Mark a device as trusted. */
  trustDevice?: Maybe<TrustDeviceMutation>;
  /** Remove trust from a device. */
  untrustDevice?: Maybe<UntrustDeviceMutation>;
  /** Create or update backup configuration for a tenant. */
  updateBackupConfig?: Maybe<UpdateBackupConfigMutation>;
  /** Change what one app may do, disconnect it, or allow it again. */
  updateConnectedApp?: Maybe<UpdateConnectedAppMutation>;
  updateCrudDemoItem?: Maybe<UpdateCrudDemoItemMutationPayload>;
  updateCurrentUser?: Maybe<UpdateCurrentUserMutationPayload>;
  updateDefaultPaymentMethod?: Maybe<UpdateDefaultPaymentMethodMutationPayload>;
  updateNotification?: Maybe<UpdateNotificationMutationPayload>;
  /**
   * Update an existing organization role.
   *
   * SECURITY:
   * - Requires 'org.roles.manage' permission
   * - Cannot modify the Owner role
   * - Users can only add permissions they themselves have (except owners)
   */
  updateOrganizationRole?: Maybe<UpdateOrganizationRoleMutation>;
  updatePaymentIntent?: Maybe<UpdatePaymentIntentMutationPayload>;
  /** Update an existing SSO connection. */
  updateSsoConnection?: Maybe<UpdateSsoConnectionMutationPayload>;
  updateTenant?: Maybe<UpdateTenantMutationPayload>;
  /** Mutation to enable or disable action logging for a tenant. */
  updateTenantActionLogging?: Maybe<UpdateTenantActionLoggingMutation>;
  updateTenantMembership?: Maybe<UpdateTenantMembershipMutationPayload>;
  validateOtp?: Maybe<ValidateOtpMutationPayload>;
  verifyOtp?: Maybe<VerifyOtpMutationPayload>;
};


export type ApiMutationAcceptTenantInvitationArgs = {
  input: AcceptTenantInvitationMutationInput;
};


export type ApiMutationActivateSsoConnectionArgs = {
  input: ActivateSsoConnectionMutationInput;
};


export type ApiMutationAssignRolesToMemberArgs = {
  membershipId: Scalars['ID']['input'];
  roleIds: Array<InputMaybe<Scalars['ID']['input']>>;
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationBlockDeviceArgs = {
  id: Scalars['ID']['input'];
  reason?: InputMaybe<Scalars['String']['input']>;
};


export type ApiMutationCancelActiveSubscriptionArgs = {
  input: CancelActiveSubscriptionMutationInput;
};


export type ApiMutationChangeActiveSubscriptionArgs = {
  input: ChangeActiveSubscriptionMutationInput;
};


export type ApiMutationChangePasswordArgs = {
  input: ChangePasswordMutationInput;
};


export type ApiMutationConfirmArgs = {
  input: ConfirmEmailMutationInput;
};


export type ApiMutationCreateCrudDemoItemArgs = {
  input: CreateCrudDemoItemMutationInput;
};


export type ApiMutationCreateDocumentDemoItemArgs = {
  input: CreateDocumentDemoItemMutationInput;
};


export type ApiMutationCreateFavoriteContentfulDemoItemArgs = {
  input: CreateFavoriteContentfulDemoItemMutationInput;
};


export type ApiMutationCreateOrganizationRoleArgs = {
  color?: InputMaybe<RoleColor>;
  description?: InputMaybe<Scalars['String']['input']>;
  name: Scalars['String']['input'];
  permissionIds: Array<InputMaybe<Scalars['ID']['input']>>;
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationCreatePaymentIntentArgs = {
  input: CreatePaymentIntentMutationInput;
};


export type ApiMutationCreateScimTokenArgs = {
  input: CreateScimTokenMutationInput;
};


export type ApiMutationCreateSetupIntentArgs = {
  input: CreateSetupIntentMutationInput;
};


export type ApiMutationCreateSsoConnectionArgs = {
  input: CreateSsoConnectionMutationInput;
};


export type ApiMutationCreateTenantArgs = {
  input: CreateTenantMutationInput;
};


export type ApiMutationCreateTenantInvitationArgs = {
  input: CreateTenantInvitationMutationInput;
};


export type ApiMutationDeactivateSsoConnectionArgs = {
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationDeclineTenantInvitationArgs = {
  input: DeclineTenantInvitationMutationInput;
};


export type ApiMutationDeleteBackupArgs = {
  backupId: Scalars['ID']['input'];
};


export type ApiMutationDeleteCrudDemoItemArgs = {
  input: DeleteCrudDemoItemMutationInput;
};


export type ApiMutationDeleteDocumentDemoItemArgs = {
  input: DeleteDocumentDemoItemMutationInput;
};


export type ApiMutationDeleteFavoriteContentfulDemoItemArgs = {
  input: DeleteFavoriteContentfulDemoItemMutationInput;
};


export type ApiMutationDeleteOrganizationRoleArgs = {
  id: Scalars['ID']['input'];
  replacementRoleId?: InputMaybe<Scalars['ID']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationDeletePasskeyArgs = {
  input: DeletePasskeyMutationInput;
};


export type ApiMutationDeletePaymentMethodArgs = {
  input: DeletePaymentMethodMutationInput;
};


export type ApiMutationDeleteSsoConnectionArgs = {
  input: DeleteSsoConnectionMutationInput;
};


export type ApiMutationDeleteTenantArgs = {
  input: DeleteTenantMutationInput;
};


export type ApiMutationDeleteTenantMembershipArgs = {
  input: DeleteTenantMembershipMutationInput;
};


export type ApiMutationDeleteTenantPasskeyArgs = {
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationDisableOtpArgs = {
  input: DisableOtpMutationInput;
};


export type ApiMutationDownloadBackupDecryptedArgs = {
  backupId: Scalars['ID']['input'];
};


export type ApiMutationExportActionLogsArgs = {
  actionType?: InputMaybe<Scalars['String']['input']>;
  actorEmail?: InputMaybe<Scalars['String']['input']>;
  entityType?: InputMaybe<Scalars['String']['input']>;
  fromDatetime?: InputMaybe<Scalars['DateTime']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
  toDatetime?: InputMaybe<Scalars['DateTime']['input']>;
};


export type ApiMutationGenerateOtpArgs = {
  input: GenerateOtpMutationInput;
};


export type ApiMutationGenerateSaasIdeasArgs = {
  input: GenerateSaasIdeasMutationInput;
};


export type ApiMutationMarkReadAllNotificationsArgs = {
  input: MarkReadAllNotificationsMutationInput;
};


export type ApiMutationPasswordResetArgs = {
  input: PasswordResetMutationInput;
};


export type ApiMutationPasswordResetConfirmArgs = {
  input: PasswordResetConfirmationMutationInput;
};


export type ApiMutationPublishTranslationsArgs = {
  input: PublishTranslationsMutationInput;
};


export type ApiMutationRemoveRoleFromMemberArgs = {
  membershipId: Scalars['ID']['input'];
  roleId: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationRenamePasskeyArgs = {
  id: Scalars['ID']['input'];
  name: Scalars['String']['input'];
};


export type ApiMutationResendTenantInvitationArgs = {
  input: ResendTenantInvitationMutationInput;
};


export type ApiMutationRestoreBackupArgs = {
  backupId: Scalars['ID']['input'];
  conflictStrategy: ConflictStrategyEnum;
};


export type ApiMutationRevokeScimTokenArgs = {
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationRevokeSessionArgs = {
  reason?: InputMaybe<Scalars['String']['input']>;
  sessionId: Scalars['String']['input'];
};


export type ApiMutationRollbackTranslationsArgs = {
  input: RollbackTranslationsMutationInput;
};


export type ApiMutationSendAiMessageArgs = {
  conversationId: Scalars['String']['input'];
  history?: InputMaybe<Array<InputMaybe<Scalars['JSONString']['input']>>>;
  message: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};


export type ApiMutationSigmarailCancelBacktestArgs = {
  jobId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailEditStrategyArgs = {
  expectedHash: Scalars['String']['input'];
  irId: Scalars['String']['input'];
  operations: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailOverrideValidatorRejectionArgs = {
  reason: Scalars['String']['input'];
  rejectionId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailRecordExperimentDecisionArgs = {
  decision: Scalars['String']['input'];
  evidence?: InputMaybe<Scalars['GenericScalar']['input']>;
  jobId: Scalars['String']['input'];
  rationale: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailRecordRiskSignOffArgs = {
  contentHash: Scalars['String']['input'];
  irId: Scalars['String']['input'];
  label: Scalars['String']['input'];
  limits: Scalars['GenericScalar']['input'];
  rationale: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailRecordValidatorDecisionArgs = {
  contentHash: Scalars['String']['input'];
  decision: Scalars['String']['input'];
  irId: Scalars['String']['input'];
  label: Scalars['String']['input'];
  rationale?: InputMaybe<Scalars['String']['input']>;
  reasons?: InputMaybe<Array<Scalars['String']['input']>>;
  runIds: Array<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailRequestDeploymentArgs = {
  accountType?: InputMaybe<Scalars['String']['input']>;
  action: Scalars['String']['input'];
  approvalRunId?: InputMaybe<Scalars['String']['input']>;
  cancelPendingSale?: InputMaybe<Scalars['Boolean']['input']>;
  deploymentId?: InputMaybe<Scalars['String']['input']>;
  irId?: InputMaybe<Scalars['String']['input']>;
  startingCash?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailSaveScreenArgs = {
  screenDescription?: InputMaybe<Scalars['String']['input']>;
  screenName: Scalars['String']['input'];
  sourceTemplateId?: InputMaybe<Scalars['String']['input']>;
  spec: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailSaveStrategyArgs = {
  category?: InputMaybe<Scalars['String']['input']>;
  expectedHash?: InputMaybe<Scalars['String']['input']>;
  irId: Scalars['String']['input'];
  notes?: InputMaybe<Scalars['String']['input']>;
  pipelineDocument: Scalars['GenericScalar']['input'];
  tags?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  tenantId: Scalars['ID']['input'];
  title: Scalars['String']['input'];
};


export type ApiMutationSigmarailSubmitBacktestArgs = {
  benchmark?: InputMaybe<Scalars['String']['input']>;
  costAssumptions: Scalars['GenericScalar']['input'];
  endDate: Scalars['String']['input'];
  idempotencyKey: Scalars['String']['input'];
  initialCash?: InputMaybe<Scalars['Float']['input']>;
  irId: Scalars['String']['input'];
  outOfSamplePeriod?: InputMaybe<Scalars['GenericScalar']['input']>;
  startDate: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSigmarailWithdrawRiskSignOffArgs = {
  label: Scalars['String']['input'];
  reason: Scalars['String']['input'];
  signOffId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationSignUpArgs = {
  input: SingUpMutationInput;
};


export type ApiMutationSyncTranslationKeysArgs = {
  input: SyncTranslationKeysMutationInput;
};


export type ApiMutationTestSsoConnectionArgs = {
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationTokenAuthArgs = {
  input: ObtainTokenMutationInput;
};


export type ApiMutationTriggerBackupArgs = {
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationTrustDeviceArgs = {
  id: Scalars['ID']['input'];
};


export type ApiMutationUntrustDeviceArgs = {
  id: Scalars['ID']['input'];
};


export type ApiMutationUpdateBackupConfigArgs = {
  input: BackupConfigInput;
};


export type ApiMutationUpdateConnectedAppArgs = {
  allowed?: InputMaybe<Scalars['Boolean']['input']>;
  connected?: InputMaybe<Scalars['Boolean']['input']>;
  id: Scalars['ID']['input'];
  permission?: InputMaybe<Scalars['String']['input']>;
};


export type ApiMutationUpdateCrudDemoItemArgs = {
  input: UpdateCrudDemoItemMutationInput;
};


export type ApiMutationUpdateCurrentUserArgs = {
  input: UpdateCurrentUserMutationInput;
};


export type ApiMutationUpdateDefaultPaymentMethodArgs = {
  input: UpdateDefaultPaymentMethodMutationInput;
};


export type ApiMutationUpdateNotificationArgs = {
  input: UpdateNotificationMutationInput;
};


export type ApiMutationUpdateOrganizationRoleArgs = {
  color?: InputMaybe<RoleColor>;
  description?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['ID']['input'];
  name?: InputMaybe<Scalars['String']['input']>;
  permissionIds?: InputMaybe<Array<InputMaybe<Scalars['ID']['input']>>>;
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationUpdatePaymentIntentArgs = {
  input: UpdatePaymentIntentMutationInput;
};


export type ApiMutationUpdateSsoConnectionArgs = {
  input: UpdateSsoConnectionMutationInput;
};


export type ApiMutationUpdateTenantArgs = {
  input: UpdateTenantMutationInput;
};


export type ApiMutationUpdateTenantActionLoggingArgs = {
  enabled: Scalars['Boolean']['input'];
  tenantId: Scalars['ID']['input'];
};


export type ApiMutationUpdateTenantMembershipArgs = {
  input: UpdateTenantMembershipMutationInput;
};


export type ApiMutationValidateOtpArgs = {
  input: ValidateOtpMutationInput;
};


export type ApiMutationVerifyOtpArgs = {
  input: VerifyOtpMutationInput;
};

export type ApiSubscription = {
  __typename?: 'ApiSubscription';
  aiChat?: Maybe<AiChatSubscription>;
  notificationCreated?: Maybe<NotificationCreatedSubscription>;
};


export type ApiSubscriptionAiChatArgs = {
  conversationId: Scalars['String']['input'];
};

/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/appConfig) */
export type AppConfig = Entry & {
  __typename?: 'AppConfig';
  contentfulMetadata: ContentfulMetadata;
  linkedFrom?: Maybe<AppConfigLinkingCollections>;
  name?: Maybe<Scalars['String']['output']>;
  privacyPolicy?: Maybe<Scalars['String']['output']>;
  sys: Sys;
  termsAndConditions?: Maybe<Scalars['String']['output']>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/appConfig) */
export type AppConfigLinkedFromArgs = {
  allowedLocales?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/appConfig) */
export type AppConfigNameArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/appConfig) */
export type AppConfigPrivacyPolicyArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/appConfig) */
export type AppConfigTermsAndConditionsArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};

export type AppConfigCollection = {
  __typename?: 'AppConfigCollection';
  items: Array<Maybe<AppConfig>>;
  limit: Scalars['Int']['output'];
  skip: Scalars['Int']['output'];
  total: Scalars['Int']['output'];
};

export type AppConfigFilter = {
  AND?: InputMaybe<Array<InputMaybe<AppConfigFilter>>>;
  OR?: InputMaybe<Array<InputMaybe<AppConfigFilter>>>;
  contentfulMetadata?: InputMaybe<ContentfulMetadataFilter>;
  name?: InputMaybe<Scalars['String']['input']>;
  name_contains?: InputMaybe<Scalars['String']['input']>;
  name_exists?: InputMaybe<Scalars['Boolean']['input']>;
  name_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  name_not?: InputMaybe<Scalars['String']['input']>;
  name_not_contains?: InputMaybe<Scalars['String']['input']>;
  name_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  privacyPolicy?: InputMaybe<Scalars['String']['input']>;
  privacyPolicy_contains?: InputMaybe<Scalars['String']['input']>;
  privacyPolicy_exists?: InputMaybe<Scalars['Boolean']['input']>;
  privacyPolicy_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  privacyPolicy_not?: InputMaybe<Scalars['String']['input']>;
  privacyPolicy_not_contains?: InputMaybe<Scalars['String']['input']>;
  privacyPolicy_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  sys?: InputMaybe<SysFilter>;
  termsAndConditions?: InputMaybe<Scalars['String']['input']>;
  termsAndConditions_contains?: InputMaybe<Scalars['String']['input']>;
  termsAndConditions_exists?: InputMaybe<Scalars['Boolean']['input']>;
  termsAndConditions_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  termsAndConditions_not?: InputMaybe<Scalars['String']['input']>;
  termsAndConditions_not_contains?: InputMaybe<Scalars['String']['input']>;
  termsAndConditions_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};

export type AppConfigLinkingCollections = {
  __typename?: 'AppConfigLinkingCollections';
  entryCollection?: Maybe<EntryCollection>;
};


export type AppConfigLinkingCollectionsEntryCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
};

export enum AppConfigOrder {
  NAME_ASC = 'name_ASC',
  NAME_DESC = 'name_DESC',
  SYS_FIRSTPUBLISHEDAT_ASC = 'sys_firstPublishedAt_ASC',
  SYS_FIRSTPUBLISHEDAT_DESC = 'sys_firstPublishedAt_DESC',
  SYS_ID_ASC = 'sys_id_ASC',
  SYS_ID_DESC = 'sys_id_DESC',
  SYS_PUBLISHEDAT_ASC = 'sys_publishedAt_ASC',
  SYS_PUBLISHEDAT_DESC = 'sys_publishedAt_DESC',
  SYS_PUBLISHEDVERSION_ASC = 'sys_publishedVersion_ASC',
  SYS_PUBLISHEDVERSION_DESC = 'sys_publishedVersion_DESC'
}

export type AppPermissionType = {
  __typename?: 'AppPermissionType';
  allowed: Scalars['Boolean']['output'];
  code: Scalars['String']['output'];
  description: Scalars['String']['output'];
  /** read or write. */
  kind: Scalars['String']['output'];
  title: Scalars['String']['output'];
};

/** Represents a binary file in a space. An asset can be any file type. */
export type Asset = {
  __typename?: 'Asset';
  contentType?: Maybe<Scalars['String']['output']>;
  contentfulMetadata: ContentfulMetadata;
  description?: Maybe<Scalars['String']['output']>;
  fileName?: Maybe<Scalars['String']['output']>;
  height?: Maybe<Scalars['Int']['output']>;
  linkedFrom?: Maybe<AssetLinkingCollections>;
  size?: Maybe<Scalars['Int']['output']>;
  sys: Sys;
  title?: Maybe<Scalars['String']['output']>;
  url?: Maybe<Scalars['String']['output']>;
  width?: Maybe<Scalars['Int']['output']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetContentTypeArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetDescriptionArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetFileNameArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetHeightArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetLinkedFromArgs = {
  allowedLocales?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetSizeArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetTitleArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetUrlArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
  transform?: InputMaybe<ImageTransformOptions>;
};


/** Represents a binary file in a space. An asset can be any file type. */
export type AssetWidthArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};

export type AssetCollection = {
  __typename?: 'AssetCollection';
  items: Array<Maybe<Asset>>;
  limit: Scalars['Int']['output'];
  skip: Scalars['Int']['output'];
  total: Scalars['Int']['output'];
};

export type AssetFilter = {
  AND?: InputMaybe<Array<InputMaybe<AssetFilter>>>;
  OR?: InputMaybe<Array<InputMaybe<AssetFilter>>>;
  contentType?: InputMaybe<Scalars['String']['input']>;
  contentType_contains?: InputMaybe<Scalars['String']['input']>;
  contentType_exists?: InputMaybe<Scalars['Boolean']['input']>;
  contentType_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  contentType_not?: InputMaybe<Scalars['String']['input']>;
  contentType_not_contains?: InputMaybe<Scalars['String']['input']>;
  contentType_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  contentfulMetadata?: InputMaybe<ContentfulMetadataFilter>;
  description?: InputMaybe<Scalars['String']['input']>;
  description_contains?: InputMaybe<Scalars['String']['input']>;
  description_exists?: InputMaybe<Scalars['Boolean']['input']>;
  description_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  description_not?: InputMaybe<Scalars['String']['input']>;
  description_not_contains?: InputMaybe<Scalars['String']['input']>;
  description_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  fileName?: InputMaybe<Scalars['String']['input']>;
  fileName_contains?: InputMaybe<Scalars['String']['input']>;
  fileName_exists?: InputMaybe<Scalars['Boolean']['input']>;
  fileName_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  fileName_not?: InputMaybe<Scalars['String']['input']>;
  fileName_not_contains?: InputMaybe<Scalars['String']['input']>;
  fileName_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  height?: InputMaybe<Scalars['Int']['input']>;
  height_exists?: InputMaybe<Scalars['Boolean']['input']>;
  height_gt?: InputMaybe<Scalars['Int']['input']>;
  height_gte?: InputMaybe<Scalars['Int']['input']>;
  height_in?: InputMaybe<Array<InputMaybe<Scalars['Int']['input']>>>;
  height_lt?: InputMaybe<Scalars['Int']['input']>;
  height_lte?: InputMaybe<Scalars['Int']['input']>;
  height_not?: InputMaybe<Scalars['Int']['input']>;
  height_not_in?: InputMaybe<Array<InputMaybe<Scalars['Int']['input']>>>;
  size?: InputMaybe<Scalars['Int']['input']>;
  size_exists?: InputMaybe<Scalars['Boolean']['input']>;
  size_gt?: InputMaybe<Scalars['Int']['input']>;
  size_gte?: InputMaybe<Scalars['Int']['input']>;
  size_in?: InputMaybe<Array<InputMaybe<Scalars['Int']['input']>>>;
  size_lt?: InputMaybe<Scalars['Int']['input']>;
  size_lte?: InputMaybe<Scalars['Int']['input']>;
  size_not?: InputMaybe<Scalars['Int']['input']>;
  size_not_in?: InputMaybe<Array<InputMaybe<Scalars['Int']['input']>>>;
  sys?: InputMaybe<SysFilter>;
  title?: InputMaybe<Scalars['String']['input']>;
  title_contains?: InputMaybe<Scalars['String']['input']>;
  title_exists?: InputMaybe<Scalars['Boolean']['input']>;
  title_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  title_not?: InputMaybe<Scalars['String']['input']>;
  title_not_contains?: InputMaybe<Scalars['String']['input']>;
  title_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  url?: InputMaybe<Scalars['String']['input']>;
  url_contains?: InputMaybe<Scalars['String']['input']>;
  url_exists?: InputMaybe<Scalars['Boolean']['input']>;
  url_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  url_not?: InputMaybe<Scalars['String']['input']>;
  url_not_contains?: InputMaybe<Scalars['String']['input']>;
  url_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  width?: InputMaybe<Scalars['Int']['input']>;
  width_exists?: InputMaybe<Scalars['Boolean']['input']>;
  width_gt?: InputMaybe<Scalars['Int']['input']>;
  width_gte?: InputMaybe<Scalars['Int']['input']>;
  width_in?: InputMaybe<Array<InputMaybe<Scalars['Int']['input']>>>;
  width_lt?: InputMaybe<Scalars['Int']['input']>;
  width_lte?: InputMaybe<Scalars['Int']['input']>;
  width_not?: InputMaybe<Scalars['Int']['input']>;
  width_not_in?: InputMaybe<Array<InputMaybe<Scalars['Int']['input']>>>;
};

export type AssetLinkingCollections = {
  __typename?: 'AssetLinkingCollections';
  demoItemCollection?: Maybe<DemoItemCollection>;
  entryCollection?: Maybe<EntryCollection>;
};


export type AssetLinkingCollectionsDemoItemCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
};


export type AssetLinkingCollectionsEntryCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
};

export enum AssetOrder {
  CONTENTTYPE_ASC = 'contentType_ASC',
  CONTENTTYPE_DESC = 'contentType_DESC',
  FILENAME_ASC = 'fileName_ASC',
  FILENAME_DESC = 'fileName_DESC',
  HEIGHT_ASC = 'height_ASC',
  HEIGHT_DESC = 'height_DESC',
  SIZE_ASC = 'size_ASC',
  SIZE_DESC = 'size_DESC',
  SYS_FIRSTPUBLISHEDAT_ASC = 'sys_firstPublishedAt_ASC',
  SYS_FIRSTPUBLISHEDAT_DESC = 'sys_firstPublishedAt_DESC',
  SYS_ID_ASC = 'sys_id_ASC',
  SYS_ID_DESC = 'sys_id_DESC',
  SYS_PUBLISHEDAT_ASC = 'sys_publishedAt_ASC',
  SYS_PUBLISHEDAT_DESC = 'sys_publishedAt_DESC',
  SYS_PUBLISHEDVERSION_ASC = 'sys_publishedVersion_ASC',
  SYS_PUBLISHEDVERSION_DESC = 'sys_publishedVersion_DESC',
  URL_ASC = 'url_ASC',
  URL_DESC = 'url_DESC',
  WIDTH_ASC = 'width_ASC',
  WIDTH_DESC = 'width_DESC'
}

/**
 * Assign one or more organization roles to a member.
 *
 * SECURITY:
 * - Requires 'members.roles.edit' permission
 * - Only owners can assign the Owner role
 * - Users can only assign roles with permissions they themselves have
 * - Users cannot remove their own owner role if they're the last owner
 */
export type AssignRolesToMemberMutation = {
  __typename?: 'AssignRolesToMemberMutation';
  membership?: Maybe<TenantMembershipType>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** An enumeration. */
export enum BackupBackupRecordStatusChoices {
  /** Completed */
  COMPLETED = 'COMPLETED',
  /** Failed */
  FAILED = 'FAILED',
  /** Pending */
  PENDING = 'PENDING',
  /** Processing */
  PROCESSING = 'PROCESSING'
}

/** Input type for backup configuration. */
export type BackupConfigInput = {
  backupIntervalHours: Scalars['Int']['input'];
  /** List of user IDs to receive email notifications */
  emailRecipients?: InputMaybe<Array<InputMaybe<Scalars['ID']['input']>>>;
  enabled: Scalars['Boolean']['input'];
  /** Optional: Specific models to exclude (format: 'app_label.ModelName') */
  excludedModels?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  retentionDays: Scalars['Int']['input'];
  /** Optional: Specific models to include (format: 'app_label.ModelName') */
  selectedModels?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  /** List of module IDs to include in backups */
  selectedModules?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  tenantId: Scalars['ID']['input'];
};

/** GraphQL type for BackupConfig. */
export type BackupConfigType = Node & {
  __typename?: 'BackupConfigType';
  /** Interval between backups in hours (minimum 1 hour) */
  backupIntervalHours: Scalars['Int']['output'];
  createdAt: Scalars['DateTime']['output'];
  /** List of user IDs (as GraphQL global IDs) */
  emailRecipients?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
  /** Whether periodic backups are enabled for this tenant */
  enabled: Scalars['Boolean']['output'];
  /** List of model names excluded from backup */
  excludedModels?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Number of days to retain backup files (minimum 1 day) */
  retentionDays: Scalars['Int']['output'];
  /** List of specific model names selected */
  selectedModels?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
  /** List of module IDs selected for backup */
  selectedModules?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
  updatedAt: Scalars['DateTime']['output'];
};

/** GraphQL type for a backupable model. */
export type BackupModelType = {
  __typename?: 'BackupModelType';
  /** Django app label */
  appLabel?: Maybe<Scalars['String']['output']>;
  /** Human-readable model name */
  displayName?: Maybe<Scalars['String']['output']>;
  /** Full model name (app_label.ModelName) */
  fullName?: Maybe<Scalars['String']['output']>;
  /** Model class name */
  modelName?: Maybe<Scalars['String']['output']>;
};

/** GraphQL type for a backup module. */
export type BackupModuleType = {
  __typename?: 'BackupModuleType';
  /** Module description */
  description?: Maybe<Scalars['String']['output']>;
  /** Module identifier */
  id?: Maybe<Scalars['String']['output']>;
  /** Number of models in this module */
  modelCount?: Maybe<Scalars['Int']['output']>;
  /** Human-readable module name */
  name?: Maybe<Scalars['String']['output']>;
};

/** Connection class for paginated BackupRecord lists. */
export type BackupRecordConnection = {
  __typename?: 'BackupRecordConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<BackupRecordEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `BackupRecord` and its cursor. */
export type BackupRecordEdge = {
  __typename?: 'BackupRecordEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<BackupRecordType>;
};

/** GraphQL type for BackupRecord. */
export type BackupRecordType = Node & {
  __typename?: 'BackupRecordType';
  /** The backup configuration that triggered this backup */
  backupConfig?: Maybe<BackupConfigType>;
  createdAt: Scalars['DateTime']['output'];
  /** Signed download URL for the backup file */
  downloadUrl?: Maybe<Scalars['String']['output']>;
  /** Error message if backup failed */
  errorMessage: Scalars['String']['output'];
  /** Storage path to the backup file */
  filePath: Scalars['String']['output'];
  /** Size of the backup file in bytes */
  fileSize?: Maybe<Scalars['BigInt']['output']>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Whether this backup file is encrypted at rest */
  isEncrypted?: Maybe<Scalars['Boolean']['output']>;
  /** Count of records per model type in this backup */
  modelCounts: Scalars['JSONString']['output'];
  /** The backup record that was restored */
  restoreRecords: RestoreRecordTypeConnection;
  /** Current status of the backup */
  status: BackupBackupRecordStatusChoices;
  tenant?: Maybe<TenantType>;
  updatedAt: Scalars['DateTime']['output'];
};


/** GraphQL type for BackupRecord. */
export type BackupRecordTypeRestoreRecordsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

/** An enumeration. */
export enum BackupRestoreRecordConflictStrategyChoices {
  /** Fail on conflicts */
  FAIL = 'FAIL',
  /** Skip existing records */
  SKIP = 'SKIP',
  /** Update existing records */
  UPDATE = 'UPDATE'
}

/** An enumeration. */
export enum BackupRestoreRecordStatusChoices {
  /** Completed */
  COMPLETED = 'COMPLETED',
  /** Failed */
  FAILED = 'FAILED',
  /** Partially Completed */
  PARTIALLY_COMPLETED = 'PARTIALLY_COMPLETED',
  /** Pending */
  PENDING = 'PENDING',
  /** Processing */
  PROCESSING = 'PROCESSING'
}

/** Block a device. */
export type BlockDeviceMutation = {
  __typename?: 'BlockDeviceMutation';
  device?: Maybe<UserDeviceType>;
};

export type CancelActiveSubscriptionMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

export type CancelActiveSubscriptionMutationPayload = {
  __typename?: 'CancelActiveSubscriptionMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  subscriptionSchedule?: Maybe<SubscriptionScheduleType>;
  subscriptionScheduleEdge?: Maybe<SubscriptionScheduleEdge>;
};

export type ChangeActiveSubscriptionMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  price: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

export type ChangeActiveSubscriptionMutationPayload = {
  __typename?: 'ChangeActiveSubscriptionMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  subscriptionSchedule?: Maybe<SubscriptionScheduleType>;
  subscriptionScheduleEdge?: Maybe<SubscriptionScheduleEdge>;
};

export type ChangePasswordMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  /** New password */
  newPassword: Scalars['String']['input'];
  /** Old password */
  oldPassword: Scalars['String']['input'];
};

export type ChangePasswordMutationPayload = {
  __typename?: 'ChangePasswordMutationPayload';
  access?: Maybe<Scalars['String']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  refresh?: Maybe<Scalars['String']['output']>;
};

export type ChargeConnection = {
  __typename?: 'ChargeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<ChargeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `Charge` and its cursor. */
export type ChargeEdge = {
  __typename?: 'ChargeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripeChargeType>;
};

export type ConfirmEmailMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  token: Scalars['String']['input'];
  user: Scalars['String']['input'];
};

export type ConfirmEmailMutationPayload = {
  __typename?: 'ConfirmEmailMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Enum for backup restore conflict strategies. */
export enum ConflictStrategyEnum {
  FAIL = 'FAIL',
  SKIP = 'SKIP',
  UPDATE = 'UPDATE'
}

/** An app that uses SigmaRail as the current person, and what it may do. */
export type ConnectedAppType = {
  __typename?: 'ConnectedAppType';
  connected: Scalars['Boolean']['output'];
  firstConnectedAt: Scalars['DateTime']['output'];
  id: Scalars['ID']['output'];
  lastUsedAt: Scalars['DateTime']['output'];
  /** What the app calls itself. */
  name: Scalars['String']['output'];
  permissions: Array<AppPermissionType>;
  /** True when apps SigmaRail can't tell apart use this one entry. */
  shared: Scalars['Boolean']['output'];
};

export type ContentfulDemoItemFavoriteConnection = {
  __typename?: 'ContentfulDemoItemFavoriteConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<ContentfulDemoItemFavoriteEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `ContentfulDemoItemFavorite` and its cursor. */
export type ContentfulDemoItemFavoriteEdge = {
  __typename?: 'ContentfulDemoItemFavoriteEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<ContentfulDemoItemFavoriteType>;
};

export type ContentfulDemoItemFavoriteType = Node & {
  __typename?: 'ContentfulDemoItemFavoriteType';
  createdAt: Scalars['DateTime']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  item: ContentfulDemoItemType;
  updatedAt: Scalars['DateTime']['output'];
  user: CurrentUserType;
};

export type ContentfulDemoItemFavoriteTypeConnection = {
  __typename?: 'ContentfulDemoItemFavoriteTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<ContentfulDemoItemFavoriteTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `ContentfulDemoItemFavoriteType` and its cursor. */
export type ContentfulDemoItemFavoriteTypeEdge = {
  __typename?: 'ContentfulDemoItemFavoriteTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<ContentfulDemoItemFavoriteType>;
};

export type ContentfulDemoItemType = Node & {
  __typename?: 'ContentfulDemoItemType';
  contentfuldemoitemfavoriteSet: ContentfulDemoItemFavoriteTypeConnection;
  fields: Scalars['JSONString']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  isPublished: Scalars['Boolean']['output'];
  pk?: Maybe<Scalars['String']['output']>;
};


export type ContentfulDemoItemTypeContentfuldemoitemfavoriteSetArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

export type ContentfulMetadata = {
  __typename?: 'ContentfulMetadata';
  tags: Array<Maybe<ContentfulTag>>;
};

export type ContentfulMetadataFilter = {
  tags?: InputMaybe<ContentfulMetadataTagsFilter>;
  tags_exists?: InputMaybe<Scalars['Boolean']['input']>;
};

export type ContentfulMetadataTagsFilter = {
  id_contains_all?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  id_contains_none?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  id_contains_some?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};

/**
 * Represents a tag entity for finding and organizing content easily.
 *     Find out more here: https://www.contentful.com/developers/docs/references/content-delivery-api/#/reference/content-tags
 */
export type ContentfulTag = {
  __typename?: 'ContentfulTag';
  id?: Maybe<Scalars['String']['output']>;
  name?: Maybe<Scalars['String']['output']>;
};

export type CreateCrudDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  name: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

export type CreateCrudDemoItemMutationPayload = {
  __typename?: 'CreateCrudDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  crudDemoItem?: Maybe<CrudDemoItemType>;
  crudDemoItemEdge?: Maybe<CrudDemoItemEdge>;
};

export type CreateDocumentDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  file?: InputMaybe<Scalars['Upload']['input']>;
};

export type CreateDocumentDemoItemMutationPayload = {
  __typename?: 'CreateDocumentDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  documentDemoItem?: Maybe<DocumentDemoItemType>;
  documentDemoItemEdge?: Maybe<DocumentDemoItemEdge>;
};

export type CreateFavoriteContentfulDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  item: Scalars['String']['input'];
};

export type CreateFavoriteContentfulDemoItemMutationPayload = {
  __typename?: 'CreateFavoriteContentfulDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  contentfulDemoItemFavorite?: Maybe<ContentfulDemoItemFavoriteType>;
  contentfulDemoItemFavoriteEdge?: Maybe<ContentfulDemoItemFavoriteEdge>;
};

/**
 * Create a new custom organization role.
 *
 * SECURITY:
 * - Requires 'org.roles.manage' permission
 * - Users can only create roles with permissions they themselves have (except owners)
 */
export type CreateOrganizationRoleMutation = {
  __typename?: 'CreateOrganizationRoleMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
  role?: Maybe<OrganizationRoleType>;
};

export type CreatePaymentIntentMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  product: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

export type CreatePaymentIntentMutationPayload = {
  __typename?: 'CreatePaymentIntentMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  paymentIntent?: Maybe<StripePaymentIntentType>;
};

export type CreateScimTokenMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  expiresInDays?: InputMaybe<Scalars['Int']['input']>;
  name: Scalars['String']['input'];
  ssoConnectionId?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

/** Create a new SCIM token. */
export type CreateScimTokenMutationPayload = {
  __typename?: 'CreateSCIMTokenMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  expiresInDays?: Maybe<Scalars['Int']['output']>;
  name?: Maybe<Scalars['String']['output']>;
  rawToken?: Maybe<Scalars['String']['output']>;
  scimToken?: Maybe<ScimTokenType>;
  ssoConnectionId?: Maybe<Scalars['String']['output']>;
  tenantId?: Maybe<Scalars['String']['output']>;
};

export type CreateSsoConnectionMutationInput = {
  /** List of email domains allowed to use this SSO connection */
  allowedDomains?: InputMaybe<Scalars['JSONString']['input']>;
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  connectionType?: InputMaybe<Connection_Type>;
  /** When enabled, users from allowed domains must use SSO to access this tenant. Password login will not grant access. */
  enforceSso?: InputMaybe<Scalars['Boolean']['input']>;
  /** Mapping of IdP groups to tenant roles */
  groupRoleMapping?: InputMaybe<Scalars['JSONString']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  /** Automatically create users on first SSO login */
  jitProvisioningEnabled?: InputMaybe<Scalars['Boolean']['input']>;
  /** Display name for this SSO connection */
  name: Scalars['String']['input'];
  oidcAuthorizationEndpoint?: InputMaybe<Scalars['String']['input']>;
  /** Mapping of OIDC claims to user fields */
  oidcClaimMapping?: InputMaybe<Scalars['JSONString']['input']>;
  oidcClientId?: InputMaybe<Scalars['String']['input']>;
  oidcClientSecret?: InputMaybe<Scalars['String']['input']>;
  oidcIssuer?: InputMaybe<Scalars['String']['input']>;
  oidcJwksUri?: InputMaybe<Scalars['String']['input']>;
  /** Space-separated list of OAuth scopes */
  oidcScopes?: InputMaybe<Scalars['String']['input']>;
  oidcTokenEndpoint?: InputMaybe<Scalars['String']['input']>;
  oidcUserinfoEndpoint?: InputMaybe<Scalars['String']['input']>;
  /** Mapping of SAML attributes to user fields */
  samlAttributeMapping?: InputMaybe<Scalars['JSONString']['input']>;
  /** IdP X.509 certificate (PEM format) - for local development */
  samlCertificate?: InputMaybe<Scalars['String']['input']>;
  samlEntityId?: InputMaybe<Scalars['String']['input']>;
  samlNameIdFormat?: InputMaybe<Saml_Name_Id_Format>;
  /** Single Logout URL */
  samlSloUrl?: InputMaybe<Scalars['String']['input']>;
  samlSsoUrl?: InputMaybe<Scalars['String']['input']>;
  samlWantAssertionsSigned?: InputMaybe<Scalars['Boolean']['input']>;
  samlWantResponseSigned?: InputMaybe<Scalars['Boolean']['input']>;
  status?: InputMaybe<Status>;
  tenantId: Scalars['String']['input'];
};

/** Create a new SSO connection. */
export type CreateSsoConnectionMutationPayload = {
  __typename?: 'CreateSSOConnectionMutationPayload';
  /** List of email domains allowed to use this SSO connection */
  allowedDomains?: Maybe<Scalars['JSONString']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  connectionType?: Maybe<Connection_Type>;
  createdAt?: Maybe<Scalars['DateTime']['output']>;
  /** When enabled, users from allowed domains must use SSO to access this tenant. Password login will not grant access. */
  enforceSso?: Maybe<Scalars['Boolean']['output']>;
  /** Mapping of IdP groups to tenant roles */
  groupRoleMapping?: Maybe<Scalars['JSONString']['output']>;
  id?: Maybe<Scalars['String']['output']>;
  /** Automatically create users on first SSO login */
  jitProvisioningEnabled?: Maybe<Scalars['Boolean']['output']>;
  lastLoginAt?: Maybe<Scalars['DateTime']['output']>;
  loginCount?: Maybe<Scalars['Int']['output']>;
  metadataLastUpdated?: Maybe<Scalars['DateTime']['output']>;
  /** Display name for this SSO connection */
  name?: Maybe<Scalars['String']['output']>;
  oidcAuthorizationEndpoint?: Maybe<Scalars['String']['output']>;
  /** Mapping of OIDC claims to user fields */
  oidcClaimMapping?: Maybe<Scalars['JSONString']['output']>;
  oidcClientId?: Maybe<Scalars['String']['output']>;
  oidcIssuer?: Maybe<Scalars['String']['output']>;
  oidcJwksUri?: Maybe<Scalars['String']['output']>;
  /** Space-separated list of OAuth scopes */
  oidcScopes?: Maybe<Scalars['String']['output']>;
  oidcTokenEndpoint?: Maybe<Scalars['String']['output']>;
  oidcUserinfoEndpoint?: Maybe<Scalars['String']['output']>;
  /** Mapping of SAML attributes to user fields */
  samlAttributeMapping?: Maybe<Scalars['JSONString']['output']>;
  /** IdP X.509 certificate (PEM format) - for local development */
  samlCertificate?: Maybe<Scalars['String']['output']>;
  samlEntityId?: Maybe<Scalars['String']['output']>;
  samlNameIdFormat?: Maybe<Saml_Name_Id_Format>;
  /** Single Logout URL */
  samlSloUrl?: Maybe<Scalars['String']['output']>;
  samlSsoUrl?: Maybe<Scalars['String']['output']>;
  samlWantAssertionsSigned?: Maybe<Scalars['Boolean']['output']>;
  samlWantResponseSigned?: Maybe<Scalars['Boolean']['output']>;
  spMetadataXml?: Maybe<Scalars['String']['output']>;
  ssoConnection?: Maybe<SsoConnectionType>;
  status?: Maybe<Status>;
  updatedAt?: Maybe<Scalars['DateTime']['output']>;
};

export type CreateSetupIntentMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

export type CreateSetupIntentMutationPayload = {
  __typename?: 'CreateSetupIntentMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  setupIntent?: Maybe<StripeSetupIntentType>;
};

export type CreateTenantInvitationMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  email: Scalars['String']['input'];
  /** List of organization role IDs to assign to the invited member */
  organizationRoleIds?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  role?: InputMaybe<TenantUserRole>;
  tenantId: Scalars['String']['input'];
};

export type CreateTenantInvitationMutationPayload = {
  __typename?: 'CreateTenantInvitationMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type CreateTenantMutationInput = {
  billingEmail?: InputMaybe<Scalars['String']['input']>;
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  name: Scalars['String']['input'];
};

export type CreateTenantMutationPayload = {
  __typename?: 'CreateTenantMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  tenant?: Maybe<TenantType>;
  tenantEdge?: Maybe<TenantEdge>;
};

export type CrudDemoItemConnection = {
  __typename?: 'CrudDemoItemConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<CrudDemoItemEdge>>;
  pageCursors?: Maybe<PageCursors>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `CrudDemoItem` and its cursor. */
export type CrudDemoItemEdge = {
  __typename?: 'CrudDemoItemEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<CrudDemoItemType>;
};

export type CrudDemoItemType = Node & {
  __typename?: 'CrudDemoItemType';
  createdBy?: Maybe<CurrentUserType>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  name: Scalars['String']['output'];
  tenant?: Maybe<TenantType>;
};

/** A Relay edge containing a `CurrentUser` and its cursor. */
export type CurrentUserEdge = {
  __typename?: 'CurrentUserEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<UserProfileType>;
};

export type CurrentUserType = {
  __typename?: 'CurrentUserType';
  appearance?: Maybe<Scalars['String']['output']>;
  avatar?: Maybe<Scalars['String']['output']>;
  benchmarkPreferences?: Maybe<Scalars['JSONString']['output']>;
  chartPreferences?: Maybe<Scalars['JSONString']['output']>;
  email: Scalars['String']['output'];
  firstName?: Maybe<Scalars['String']['output']>;
  id: Scalars['ID']['output'];
  language?: Maybe<Scalars['String']['output']>;
  lastName?: Maybe<Scalars['String']['output']>;
  otpEnabled: Scalars['Boolean']['output'];
  otpVerified: Scalars['Boolean']['output'];
  roles?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
  tablePreferences?: Maybe<Scalars['JSONString']['output']>;
  tenants?: Maybe<Array<Maybe<TenantType>>>;
  themePreset?: Maybe<Scalars['String']['output']>;
  watchlistPreferences?: Maybe<Scalars['JSONString']['output']>;
};

/** Deactivate an SSO connection. Requires tenantId for tenant context. */
export type DeactivateSsoConnectionMutation = {
  __typename?: 'DeactivateSSOConnectionMutation';
  ssoConnection?: Maybe<SsoConnectionType>;
};

export type DeclineTenantInvitationMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['String']['input'];
  /** Token */
  token: Scalars['String']['input'];
};

export type DeclineTenantInvitationMutationPayload = {
  __typename?: 'DeclineTenantInvitationMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Delete a backup record and its file. */
export type DeleteBackupMutation = {
  __typename?: 'DeleteBackupMutation';
  error?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type DeleteCrudDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

export type DeleteCrudDemoItemMutationPayload = {
  __typename?: 'DeleteCrudDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

export type DeleteDocumentDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
};

export type DeleteDocumentDemoItemMutationPayload = {
  __typename?: 'DeleteDocumentDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

export type DeleteFavoriteContentfulDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  item?: InputMaybe<Scalars['String']['input']>;
};

export type DeleteFavoriteContentfulDemoItemMutationPayload = {
  __typename?: 'DeleteFavoriteContentfulDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

/**
 * Delete an organization role.
 *
 * If there are members with this role, a replacement_role_id must be provided.
 *
 * SECURITY:
 * - Requires 'org.roles.manage' permission
 * - Cannot delete system roles (Owner, Admin, Member)
 */
export type DeleteOrganizationRoleMutation = {
  __typename?: 'DeleteOrganizationRoleMutation';
  affectedMemberCount?: Maybe<Scalars['Int']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type DeletePasskeyMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
};

/** Delete a passkey. */
export type DeletePasskeyMutationPayload = {
  __typename?: 'DeletePasskeyMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

export type DeletePaymentMethodMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

export type DeletePaymentMethodMutationPayload = {
  __typename?: 'DeletePaymentMethodMutationPayload';
  activeSubscription?: Maybe<SubscriptionScheduleType>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

export type DeleteSsoConnectionMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

/** Delete an SSO connection. Requires tenantId in input for tenant context. */
export type DeleteSsoConnectionMutationPayload = {
  __typename?: 'DeleteSSOConnectionMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

export type DeleteTenantMembershipMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

/**
 * Delete/remove a member from the organization.
 *
 * SECURITY:
 * - Requires 'members.remove' permission to remove other members
 * - Users can always remove themselves (leave organization)
 * - Only owners can remove other owners
 * - Cannot remove the last owner
 */
export type DeleteTenantMembershipMutationPayload = {
  __typename?: 'DeleteTenantMembershipMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

export type DeleteTenantMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
};

/** Mutation to delete a tenant from the system. */
export type DeleteTenantMutationPayload = {
  __typename?: 'DeleteTenantMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  deletedIds?: Maybe<Array<Maybe<Scalars['ID']['output']>>>;
};

/** Delete a passkey as tenant admin (for any tenant member). Requires tenantId for tenant context. */
export type DeleteTenantPasskeyMutation = {
  __typename?: 'DeleteTenantPasskeyMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/demoItem) */
export type DemoItem = Entry & {
  __typename?: 'DemoItem';
  contentfulMetadata: ContentfulMetadata;
  description?: Maybe<Scalars['String']['output']>;
  image?: Maybe<Asset>;
  linkedFrom?: Maybe<DemoItemLinkingCollections>;
  sys: Sys;
  title?: Maybe<Scalars['String']['output']>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/demoItem) */
export type DemoItemDescriptionArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/demoItem) */
export type DemoItemImageArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/demoItem) */
export type DemoItemLinkedFromArgs = {
  allowedLocales?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};


/** [See type definition](https://app.contentful.com/spaces/m7e7pnsr61vp/content_types/demoItem) */
export type DemoItemTitleArgs = {
  locale?: InputMaybe<Scalars['String']['input']>;
};

export type DemoItemCollection = {
  __typename?: 'DemoItemCollection';
  items: Array<Maybe<DemoItem>>;
  limit: Scalars['Int']['output'];
  skip: Scalars['Int']['output'];
  total: Scalars['Int']['output'];
};

export type DemoItemFilter = {
  AND?: InputMaybe<Array<InputMaybe<DemoItemFilter>>>;
  OR?: InputMaybe<Array<InputMaybe<DemoItemFilter>>>;
  contentfulMetadata?: InputMaybe<ContentfulMetadataFilter>;
  description?: InputMaybe<Scalars['String']['input']>;
  description_contains?: InputMaybe<Scalars['String']['input']>;
  description_exists?: InputMaybe<Scalars['Boolean']['input']>;
  description_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  description_not?: InputMaybe<Scalars['String']['input']>;
  description_not_contains?: InputMaybe<Scalars['String']['input']>;
  description_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  image_exists?: InputMaybe<Scalars['Boolean']['input']>;
  sys?: InputMaybe<SysFilter>;
  title?: InputMaybe<Scalars['String']['input']>;
  title_contains?: InputMaybe<Scalars['String']['input']>;
  title_exists?: InputMaybe<Scalars['Boolean']['input']>;
  title_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  title_not?: InputMaybe<Scalars['String']['input']>;
  title_not_contains?: InputMaybe<Scalars['String']['input']>;
  title_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};

export type DemoItemLinkingCollections = {
  __typename?: 'DemoItemLinkingCollections';
  entryCollection?: Maybe<EntryCollection>;
};


export type DemoItemLinkingCollectionsEntryCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
};

export enum DemoItemOrder {
  SYS_FIRSTPUBLISHEDAT_ASC = 'sys_firstPublishedAt_ASC',
  SYS_FIRSTPUBLISHEDAT_DESC = 'sys_firstPublishedAt_DESC',
  SYS_ID_ASC = 'sys_id_ASC',
  SYS_ID_DESC = 'sys_id_DESC',
  SYS_PUBLISHEDAT_ASC = 'sys_publishedAt_ASC',
  SYS_PUBLISHEDAT_DESC = 'sys_publishedAt_DESC',
  SYS_PUBLISHEDVERSION_ASC = 'sys_publishedVersion_ASC',
  SYS_PUBLISHEDVERSION_DESC = 'sys_publishedVersion_DESC',
  TITLE_ASC = 'title_ASC',
  TITLE_DESC = 'title_DESC'
}

export type DisableOtpMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
};

export type DisableOtpMutationPayload = {
  __typename?: 'DisableOTPMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** An enumeration. */
export enum DjstripeChargeFailureCodeChoices {
  /** Account already exists */
  ACCOUNT_ALREADY_EXISTS = 'ACCOUNT_ALREADY_EXISTS',
  /** Account country invalid address */
  ACCOUNT_COUNTRY_INVALID_ADDRESS = 'ACCOUNT_COUNTRY_INVALID_ADDRESS',
  /** Account invalid */
  ACCOUNT_INVALID = 'ACCOUNT_INVALID',
  /** Account number invalid */
  ACCOUNT_NUMBER_INVALID = 'ACCOUNT_NUMBER_INVALID',
  /** Alipay upgrade required */
  ALIPAY_UPGRADE_REQUIRED = 'ALIPAY_UPGRADE_REQUIRED',
  /** Amount too large */
  AMOUNT_TOO_LARGE = 'AMOUNT_TOO_LARGE',
  /** Amount too small */
  AMOUNT_TOO_SMALL = 'AMOUNT_TOO_SMALL',
  /** Api key expired */
  API_KEY_EXPIRED = 'API_KEY_EXPIRED',
  /** Balance insufficient */
  BALANCE_INSUFFICIENT = 'BALANCE_INSUFFICIENT',
  /** Bank account exists */
  BANK_ACCOUNT_EXISTS = 'BANK_ACCOUNT_EXISTS',
  /** Bank account unusable */
  BANK_ACCOUNT_UNUSABLE = 'BANK_ACCOUNT_UNUSABLE',
  /** Bank account unverified */
  BANK_ACCOUNT_UNVERIFIED = 'BANK_ACCOUNT_UNVERIFIED',
  /** Bitcoin upgrade required */
  BITCOIN_UPGRADE_REQUIRED = 'BITCOIN_UPGRADE_REQUIRED',
  /** Card was declined */
  CARD_DECLINED = 'CARD_DECLINED',
  /** Charge already captured */
  CHARGE_ALREADY_CAPTURED = 'CHARGE_ALREADY_CAPTURED',
  /** Charge already refunded */
  CHARGE_ALREADY_REFUNDED = 'CHARGE_ALREADY_REFUNDED',
  /** Charge disputed */
  CHARGE_DISPUTED = 'CHARGE_DISPUTED',
  /** Charge exceeds source limit */
  CHARGE_EXCEEDS_SOURCE_LIMIT = 'CHARGE_EXCEEDS_SOURCE_LIMIT',
  /** Charge expired for capture */
  CHARGE_EXPIRED_FOR_CAPTURE = 'CHARGE_EXPIRED_FOR_CAPTURE',
  /** Country unsupported */
  COUNTRY_UNSUPPORTED = 'COUNTRY_UNSUPPORTED',
  /** Coupon expired */
  COUPON_EXPIRED = 'COUPON_EXPIRED',
  /** Customer max subscriptions */
  CUSTOMER_MAX_SUBSCRIPTIONS = 'CUSTOMER_MAX_SUBSCRIPTIONS',
  /** Email invalid */
  EMAIL_INVALID = 'EMAIL_INVALID',
  /** Expired card */
  EXPIRED_CARD = 'EXPIRED_CARD',
  /** Idempotency key in use */
  IDEMPOTENCY_KEY_IN_USE = 'IDEMPOTENCY_KEY_IN_USE',
  /** Incorrect address */
  INCORRECT_ADDRESS = 'INCORRECT_ADDRESS',
  /** Incorrect security code */
  INCORRECT_CVC = 'INCORRECT_CVC',
  /** Incorrect number */
  INCORRECT_NUMBER = 'INCORRECT_NUMBER',
  /** ZIP code failed validation */
  INCORRECT_ZIP = 'INCORRECT_ZIP',
  /** Instant payouts unsupported */
  INSTANT_PAYOUTS_UNSUPPORTED = 'INSTANT_PAYOUTS_UNSUPPORTED',
  /** Invalid card type */
  INVALID_CARD_TYPE = 'INVALID_CARD_TYPE',
  /** Invalid charge amount */
  INVALID_CHARGE_AMOUNT = 'INVALID_CHARGE_AMOUNT',
  /** Invalid security code */
  INVALID_CVC = 'INVALID_CVC',
  /** Invalid expiration month */
  INVALID_EXPIRY_MONTH = 'INVALID_EXPIRY_MONTH',
  /** Invalid expiration year */
  INVALID_EXPIRY_YEAR = 'INVALID_EXPIRY_YEAR',
  /** Invalid number */
  INVALID_NUMBER = 'INVALID_NUMBER',
  /** Invalid source usage */
  INVALID_SOURCE_USAGE = 'INVALID_SOURCE_USAGE',
  /** Invalid swipe data */
  INVALID_SWIPE_DATA = 'INVALID_SWIPE_DATA',
  /** Invoice not editable */
  INVOICE_NOT_EDITABLE = 'INVOICE_NOT_EDITABLE',
  /** Invoice no customer line items */
  INVOICE_NO_CUSTOMER_LINE_ITEMS = 'INVOICE_NO_CUSTOMER_LINE_ITEMS',
  /** Invoice no subscription line items */
  INVOICE_NO_SUBSCRIPTION_LINE_ITEMS = 'INVOICE_NO_SUBSCRIPTION_LINE_ITEMS',
  /** Invoice upcoming none */
  INVOICE_UPCOMING_NONE = 'INVOICE_UPCOMING_NONE',
  /** Livemode mismatch */
  LIVEMODE_MISMATCH = 'LIVEMODE_MISMATCH',
  /** No card being charged */
  MISSING = 'MISSING',
  /** Not allowed on standard account */
  NOT_ALLOWED_ON_STANDARD_ACCOUNT = 'NOT_ALLOWED_ON_STANDARD_ACCOUNT',
  /** Order creation failed */
  ORDER_CREATION_FAILED = 'ORDER_CREATION_FAILED',
  /** Order required settings */
  ORDER_REQUIRED_SETTINGS = 'ORDER_REQUIRED_SETTINGS',
  /** Order status invalid */
  ORDER_STATUS_INVALID = 'ORDER_STATUS_INVALID',
  /** Order upstream timeout */
  ORDER_UPSTREAM_TIMEOUT = 'ORDER_UPSTREAM_TIMEOUT',
  /** Out of inventory */
  OUT_OF_INVENTORY = 'OUT_OF_INVENTORY',
  /** Parameters exclusive */
  PARAMETERS_EXCLUSIVE = 'PARAMETERS_EXCLUSIVE',
  /** Parameter invalid empty */
  PARAMETER_INVALID_EMPTY = 'PARAMETER_INVALID_EMPTY',
  /** Parameter invalid integer */
  PARAMETER_INVALID_INTEGER = 'PARAMETER_INVALID_INTEGER',
  /** Parameter invalid string blank */
  PARAMETER_INVALID_STRING_BLANK = 'PARAMETER_INVALID_STRING_BLANK',
  /** Parameter invalid string empty */
  PARAMETER_INVALID_STRING_EMPTY = 'PARAMETER_INVALID_STRING_EMPTY',
  /** Parameter missing */
  PARAMETER_MISSING = 'PARAMETER_MISSING',
  /** Parameter unknown */
  PARAMETER_UNKNOWN = 'PARAMETER_UNKNOWN',
  /** Payment intent authentication failure */
  PAYMENT_INTENT_AUTHENTICATION_FAILURE = 'PAYMENT_INTENT_AUTHENTICATION_FAILURE',
  /** Payment intent incompatible payment method */
  PAYMENT_INTENT_INCOMPATIBLE_PAYMENT_METHOD = 'PAYMENT_INTENT_INCOMPATIBLE_PAYMENT_METHOD',
  /** Payment intent invalid parameter */
  PAYMENT_INTENT_INVALID_PARAMETER = 'PAYMENT_INTENT_INVALID_PARAMETER',
  /** Payment intent payment attempt failed */
  PAYMENT_INTENT_PAYMENT_ATTEMPT_FAILED = 'PAYMENT_INTENT_PAYMENT_ATTEMPT_FAILED',
  /** Payment intent unexpected state */
  PAYMENT_INTENT_UNEXPECTED_STATE = 'PAYMENT_INTENT_UNEXPECTED_STATE',
  /** Payment method unactivated */
  PAYMENT_METHOD_UNACTIVATED = 'PAYMENT_METHOD_UNACTIVATED',
  /** Payment method unexpected state */
  PAYMENT_METHOD_UNEXPECTED_STATE = 'PAYMENT_METHOD_UNEXPECTED_STATE',
  /** Payouts not allowed */
  PAYOUTS_NOT_ALLOWED = 'PAYOUTS_NOT_ALLOWED',
  /** Platform api key expired */
  PLATFORM_API_KEY_EXPIRED = 'PLATFORM_API_KEY_EXPIRED',
  /** Postal code invalid */
  POSTAL_CODE_INVALID = 'POSTAL_CODE_INVALID',
  /** Processing error */
  PROCESSING_ERROR = 'PROCESSING_ERROR',
  /** Product inactive */
  PRODUCT_INACTIVE = 'PRODUCT_INACTIVE',
  /** Rate limit */
  RATE_LIMIT = 'RATE_LIMIT',
  /** Resource already exists */
  RESOURCE_ALREADY_EXISTS = 'RESOURCE_ALREADY_EXISTS',
  /** Resource missing */
  RESOURCE_MISSING = 'RESOURCE_MISSING',
  /** Routing number invalid */
  ROUTING_NUMBER_INVALID = 'ROUTING_NUMBER_INVALID',
  /** Secret key required */
  SECRET_KEY_REQUIRED = 'SECRET_KEY_REQUIRED',
  /** SEPA unsupported account */
  SEPA_UNSUPPORTED_ACCOUNT = 'SEPA_UNSUPPORTED_ACCOUNT',
  /** Shipping calculation failed */
  SHIPPING_CALCULATION_FAILED = 'SHIPPING_CALCULATION_FAILED',
  /** SKU inactive */
  SKU_INACTIVE = 'SKU_INACTIVE',
  /** State unsupported */
  STATE_UNSUPPORTED = 'STATE_UNSUPPORTED',
  /** Taxes calculation failed */
  TAXES_CALCULATION_FAILED = 'TAXES_CALCULATION_FAILED',
  /** Tax id invalid */
  TAX_ID_INVALID = 'TAX_ID_INVALID',
  /** Testmode charges only */
  TESTMODE_CHARGES_ONLY = 'TESTMODE_CHARGES_ONLY',
  /** TLS version unsupported */
  TLS_VERSION_UNSUPPORTED = 'TLS_VERSION_UNSUPPORTED',
  /** Token already used */
  TOKEN_ALREADY_USED = 'TOKEN_ALREADY_USED',
  /** Token in use */
  TOKEN_IN_USE = 'TOKEN_IN_USE',
  /** Transfers not allowed */
  TRANSFERS_NOT_ALLOWED = 'TRANSFERS_NOT_ALLOWED',
  /** Upstream order creation failed */
  UPSTREAM_ORDER_CREATION_FAILED = 'UPSTREAM_ORDER_CREATION_FAILED',
  /** URL invalid */
  URL_INVALID = 'URL_INVALID'
}

/** An enumeration. */
export enum DjstripeChargeStatusChoices {
  /** Failed */
  FAILED = 'FAILED',
  /** Pending */
  PENDING = 'PENDING',
  /** Succeeded */
  SUCCEEDED = 'SUCCEEDED'
}

/** An enumeration. */
export enum DjstripeInvoiceBillingReasonChoices {
  /** Automatic pending invoice item invoice */
  AUTOMATIC_PENDING_INVOICE_ITEM_INVOICE = 'AUTOMATIC_PENDING_INVOICE_ITEM_INVOICE',
  /** Manual */
  MANUAL = 'MANUAL',
  /** Subscription */
  SUBSCRIPTION = 'SUBSCRIPTION',
  /** Subscription create */
  SUBSCRIPTION_CREATE = 'SUBSCRIPTION_CREATE',
  /** Subscription cycle */
  SUBSCRIPTION_CYCLE = 'SUBSCRIPTION_CYCLE',
  /** Subscription threshold */
  SUBSCRIPTION_THRESHOLD = 'SUBSCRIPTION_THRESHOLD',
  /** Subscription update */
  SUBSCRIPTION_UPDATE = 'SUBSCRIPTION_UPDATE',
  /** Upcoming */
  UPCOMING = 'UPCOMING'
}

/** An enumeration. */
export enum DjstripeInvoiceCollectionMethodChoices {
  /** Charge automatically */
  CHARGE_AUTOMATICALLY = 'CHARGE_AUTOMATICALLY',
  /** Send invoice */
  SEND_INVOICE = 'SEND_INVOICE'
}

/** An enumeration. */
export enum DjstripeInvoiceCustomerTaxExemptChoices {
  /** Exempt */
  EXEMPT = 'EXEMPT',
  /** None */
  NONE = 'NONE',
  /** Reverse */
  REVERSE = 'REVERSE'
}

/** An enumeration. */
export enum DjstripeInvoiceStatusChoices {
  /** Draft */
  DRAFT = 'DRAFT',
  /** Open */
  OPEN = 'OPEN',
  /** Paid */
  PAID = 'PAID',
  /** Uncollectible */
  UNCOLLECTIBLE = 'UNCOLLECTIBLE',
  /** Void */
  VOID = 'VOID'
}

/** An enumeration. */
export enum DjstripePaymentMethodTypeChoices {
  /** Acss Dbit */
  ACSS_DEBIT = 'ACSS_DEBIT',
  /** Affirm */
  AFFIRM = 'AFFIRM',
  /** Afterpay Clearpay */
  AFTERPAY_CLEARPAY = 'AFTERPAY_CLEARPAY',
  /** Alipay */
  ALIPAY = 'ALIPAY',
  /** BECS Debit (Australia) */
  AU_BECS_DEBIT = 'AU_BECS_DEBIT',
  /** Bacs Direct Debit */
  BACS_DEBIT = 'BACS_DEBIT',
  /** Bancontact */
  BANCONTACT = 'BANCONTACT',
  /** BLIK */
  BLIK = 'BLIK',
  /** Boleto */
  BOLETO = 'BOLETO',
  /** Card */
  CARD = 'CARD',
  /** Card present */
  CARD_PRESENT = 'CARD_PRESENT',
  /** Customer Balance */
  CUSTOMER_BALANCE = 'CUSTOMER_BALANCE',
  /** EPS */
  EPS = 'EPS',
  /** FPX */
  FPX = 'FPX',
  /** Giropay */
  GIROPAY = 'GIROPAY',
  /** Grabpay */
  GRABPAY = 'GRABPAY',
  /** iDEAL */
  IDEAL = 'IDEAL',
  /** Interac (card present) */
  INTERAC_PRESENT = 'INTERAC_PRESENT',
  /** Klarna */
  KLARNA = 'KLARNA',
  /** Konbini */
  KONBINI = 'KONBINI',
  /** Link */
  LINK = 'LINK',
  /** OXXO */
  OXXO = 'OXXO',
  /** Przelewy24 */
  P24 = 'P24',
  /** PayNow */
  PAYNOW = 'PAYNOW',
  /** Pix */
  PIX = 'PIX',
  /** PromptPay */
  PROMPTPAY = 'PROMPTPAY',
  /** SEPA Direct Debit */
  SEPA_DEBIT = 'SEPA_DEBIT',
  /** SOFORT */
  SOFORT = 'SOFORT',
  /** ACH Direct Debit */
  US_BANK_ACCOUNT = 'US_BANK_ACCOUNT',
  /** Wechat Pay */
  WECHAT_PAY = 'WECHAT_PAY'
}

/** An enumeration. */
export enum DjstripePlanAggregateUsageChoices {
  /** Last during period */
  LAST_DURING_PERIOD = 'LAST_DURING_PERIOD',
  /** Last ever */
  LAST_EVER = 'LAST_EVER',
  /** Max */
  MAX = 'MAX',
  /** Sum */
  SUM = 'SUM'
}

/** An enumeration. */
export enum DjstripePlanBillingSchemeChoices {
  /** Per-unit */
  PER_UNIT = 'PER_UNIT',
  /** Tiered */
  TIERED = 'TIERED'
}

/** An enumeration. */
export enum DjstripePlanIntervalChoices {
  /** Day */
  DAY = 'DAY',
  /** Month */
  MONTH = 'MONTH',
  /** Week */
  WEEK = 'WEEK',
  /** Year */
  YEAR = 'YEAR'
}

/** An enumeration. */
export enum DjstripePlanTiersModeChoices {
  /** Graduated */
  GRADUATED = 'GRADUATED',
  /** Volume-based */
  VOLUME = 'VOLUME'
}

/** An enumeration. */
export enum DjstripePlanUsageTypeChoices {
  /** Licensed */
  LICENSED = 'LICENSED',
  /** Metered */
  METERED = 'METERED'
}

/** An enumeration. */
export enum DjstripePriceBillingSchemeChoices {
  /** Per-unit */
  PER_UNIT = 'PER_UNIT',
  /** Tiered */
  TIERED = 'TIERED'
}

/** An enumeration. */
export enum DjstripePriceTiersModeChoices {
  /** Graduated */
  GRADUATED = 'GRADUATED',
  /** Volume-based */
  VOLUME = 'VOLUME'
}

/** An enumeration. */
export enum DjstripePriceTypeChoices {
  /** One-time */
  ONE_TIME = 'ONE_TIME',
  /** Recurring */
  RECURRING = 'RECURRING'
}

/** An enumeration. */
export enum DjstripeProductTypeChoices {
  /** Good */
  GOOD = 'GOOD',
  /** Service */
  SERVICE = 'SERVICE'
}

/** An enumeration. */
export enum DjstripeSetupIntentCancellationReasonChoices {
  /** Abandoned */
  ABANDONED = 'ABANDONED',
  /** Duplicate */
  DUPLICATE = 'DUPLICATE',
  /** Requested by Customer */
  REQUESTED_BY_CUSTOMER = 'REQUESTED_BY_CUSTOMER'
}

/** An enumeration. */
export enum DjstripeSetupIntentStatusChoices {
  /** Cancellation invalidates the intent for future confirmation and cannot be undone. */
  CANCELED = 'CANCELED',
  /** Required actions have been handled. */
  PROCESSING = 'PROCESSING',
  /** Payment Method require additional action, such as 3D secure. */
  REQUIRES_ACTION = 'REQUIRES_ACTION',
  /** Intent is ready to be confirmed. */
  REQUIRES_CONFIRMATION = 'REQUIRES_CONFIRMATION',
  /** Intent created and requires a Payment Method to be attached. */
  REQUIRES_PAYMENT_METHOD = 'REQUIRES_PAYMENT_METHOD',
  /** Setup was successful and the payment method is optimized for future payments. */
  SUCCEEDED = 'SUCCEEDED'
}

/** An enumeration. */
export enum DjstripeSetupIntentUsageChoices {
  /** Off session */
  OFF_SESSION = 'OFF_SESSION',
  /** On session */
  ON_SESSION = 'ON_SESSION'
}

/** An enumeration. */
export enum DjstripeSubscriptionScheduleEndBehaviorChoices {
  /** Cancel */
  CANCEL = 'CANCEL',
  /** Release */
  RELEASE = 'RELEASE'
}

/** An enumeration. */
export enum DjstripeSubscriptionScheduleStatusChoices {
  /** Active */
  ACTIVE = 'ACTIVE',
  /** Canceled */
  CANCELED = 'CANCELED',
  /** Completed */
  COMPLETED = 'COMPLETED',
  /** Not started */
  NOT_STARTED = 'NOT_STARTED',
  /** Released */
  RELEASED = 'RELEASED'
}

/** An enumeration. */
export enum DjstripeSubscriptionStatusChoices {
  /** Active */
  ACTIVE = 'ACTIVE',
  /** Canceled */
  CANCELED = 'CANCELED',
  /** Incomplete */
  INCOMPLETE = 'INCOMPLETE',
  /** Incomplete Expired */
  INCOMPLETE_EXPIRED = 'INCOMPLETE_EXPIRED',
  /** Past due */
  PAST_DUE = 'PAST_DUE',
  /** Trialing */
  TRIALING = 'TRIALING',
  /** Unpaid */
  UNPAID = 'UNPAID'
}

export type DocumentDemoItemConnection = {
  __typename?: 'DocumentDemoItemConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<DocumentDemoItemEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `DocumentDemoItem` and its cursor. */
export type DocumentDemoItemEdge = {
  __typename?: 'DocumentDemoItemEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<DocumentDemoItemType>;
};

export type DocumentDemoItemType = Node & {
  __typename?: 'DocumentDemoItemType';
  createdAt: Scalars['DateTime']['output'];
  createdBy?: Maybe<CurrentUserType>;
  file?: Maybe<FileFieldType>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
};

/** Download a backup file with decryption applied in-memory. */
export type DownloadBackupDecryptedMutation = {
  __typename?: 'DownloadBackupDecryptedMutation';
  /** Decrypted backup XML content */
  content?: Maybe<Scalars['String']['output']>;
  error?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type Entry = {
  contentfulMetadata: ContentfulMetadata;
  sys: Sys;
};

export type EntryCollection = {
  __typename?: 'EntryCollection';
  items: Array<Maybe<Entry>>;
  limit: Scalars['Int']['output'];
  skip: Scalars['Int']['output'];
  total: Scalars['Int']['output'];
};

export type EntryFilter = {
  AND?: InputMaybe<Array<InputMaybe<EntryFilter>>>;
  OR?: InputMaybe<Array<InputMaybe<EntryFilter>>>;
  contentfulMetadata?: InputMaybe<ContentfulMetadataFilter>;
  sys?: InputMaybe<SysFilter>;
};

export enum EntryOrder {
  SYS_FIRSTPUBLISHEDAT_ASC = 'sys_firstPublishedAt_ASC',
  SYS_FIRSTPUBLISHEDAT_DESC = 'sys_firstPublishedAt_DESC',
  SYS_ID_ASC = 'sys_id_ASC',
  SYS_ID_DESC = 'sys_id_DESC',
  SYS_PUBLISHEDAT_ASC = 'sys_publishedAt_ASC',
  SYS_PUBLISHEDAT_DESC = 'sys_publishedAt_DESC',
  SYS_PUBLISHEDVERSION_ASC = 'sys_publishedVersion_ASC',
  SYS_PUBLISHEDVERSION_DESC = 'sys_publishedVersion_DESC'
}

/**
 * Mutation to trigger an async export of action logs.
 *
 * Creates an export job that processes in the background.
 * User receives a notification when the export is ready.
 */
export type ExportActionLogsMutation = {
  __typename?: 'ExportActionLogsMutation';
  export?: Maybe<ActionLogExportType>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type FileFieldType = {
  __typename?: 'FileFieldType';
  name?: Maybe<Scalars['String']['output']>;
  url?: Maybe<Scalars['String']['output']>;
};

export type GenerateOtpMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
};

export type GenerateOtpMutationPayload = {
  __typename?: 'GenerateOTPMutationPayload';
  base32?: Maybe<Scalars['String']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  otpauthUrl?: Maybe<Scalars['String']['output']>;
};

export type GenerateSaasIdeasMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  keywords?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
};

export type GenerateSaasIdeasMutationPayload = {
  __typename?: 'GenerateSaasIdeasMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  response?: Maybe<Scalars['String']['output']>;
};

export enum ImageFormat {
  AVIF = 'AVIF',
  /** JPG image format. */
  JPG = 'JPG',
  /**
   * Progressive JPG format stores multiple passes of an image in progressively higher detail.
   *         When a progressive image is loading, the viewer will first see a lower quality pixelated version which
   *         will gradually improve in detail, until the image is fully downloaded. This is to display an image as
   *         early as possible to make the layout look as designed.
   */
  JPG_PROGRESSIVE = 'JPG_PROGRESSIVE',
  /** PNG image format */
  PNG = 'PNG',
  /**
   * 8-bit PNG images support up to 256 colors and weigh less than the standard 24-bit PNG equivalent.
   *         The 8-bit PNG format is mostly used for simple images, such as icons or logos.
   */
  PNG8 = 'PNG8',
  /** WebP image format. */
  WEBP = 'WEBP'
}

export enum ImageResizeFocus {
  /** Focus the resizing on the bottom. */
  BOTTOM = 'BOTTOM',
  /** Focus the resizing on the bottom left. */
  BOTTOM_LEFT = 'BOTTOM_LEFT',
  /** Focus the resizing on the bottom right. */
  BOTTOM_RIGHT = 'BOTTOM_RIGHT',
  /** Focus the resizing on the center. */
  CENTER = 'CENTER',
  /** Focus the resizing on the largest face. */
  FACE = 'FACE',
  /** Focus the resizing on the area containing all the faces. */
  FACES = 'FACES',
  /** Focus the resizing on the left. */
  LEFT = 'LEFT',
  /** Focus the resizing on the right. */
  RIGHT = 'RIGHT',
  /** Focus the resizing on the top. */
  TOP = 'TOP',
  /** Focus the resizing on the top left. */
  TOP_LEFT = 'TOP_LEFT',
  /** Focus the resizing on the top right. */
  TOP_RIGHT = 'TOP_RIGHT'
}

export enum ImageResizeStrategy {
  /** Crops a part of the original image to fit into the specified dimensions. */
  CROP = 'CROP',
  /** Resizes the image to the specified dimensions, cropping the image if needed. */
  FILL = 'FILL',
  /** Resizes the image to fit into the specified dimensions. */
  FIT = 'FIT',
  /**
   * Resizes the image to the specified dimensions, padding the image if needed.
   *         Uses desired background color as padding color.
   */
  PAD = 'PAD',
  /** Resizes the image to the specified dimensions, changing the original aspect ratio if needed. */
  SCALE = 'SCALE',
  /** Creates a thumbnail from the image. */
  THUMB = 'THUMB'
}

export type ImageTransformOptions = {
  /**
   * Desired background color, used with corner radius or `PAD` resize strategy.
   *         Defaults to transparent (for `PNG`, `PNG8` and `WEBP`) or white (for `JPG` and `JPG_PROGRESSIVE`).
   */
  backgroundColor?: InputMaybe<Scalars['HexColor']['input']>;
  /**
   * Desired corner radius in pixels.
   *         Results in an image with rounded corners (pass `-1` for a full circle/ellipse).
   *         Defaults to `0`. Uses desired background color as padding color,
   *         unless the format is `JPG` or `JPG_PROGRESSIVE` and resize strategy is `PAD`, then defaults to white.
   */
  cornerRadius?: InputMaybe<Scalars['Int']['input']>;
  /** Desired image format. Defaults to the original image format. */
  format?: InputMaybe<ImageFormat>;
  /** Desired height in pixels. Defaults to the original image height. */
  height?: InputMaybe<Scalars['Dimension']['input']>;
  /**
   * Desired quality of the image in percents.
   *         Used for `PNG8`, `JPG`, `JPG_PROGRESSIVE` and `WEBP` formats.
   */
  quality?: InputMaybe<Scalars['Quality']['input']>;
  /** Desired resize focus area. Defaults to `CENTER`. */
  resizeFocus?: InputMaybe<ImageResizeFocus>;
  /** Desired resize strategy. Defaults to `FIT`. */
  resizeStrategy?: InputMaybe<ImageResizeStrategy>;
  /** Desired width in pixels. Defaults to the original image width. */
  width?: InputMaybe<Scalars['Dimension']['input']>;
};

/** Type for locale translation progress. */
export type LocaleProgressType = {
  __typename?: 'LocaleProgressType';
  code?: Maybe<Scalars['String']['output']>;
  name?: Maybe<Scalars['String']['output']>;
  progress?: Maybe<Scalars['Float']['output']>;
  publishedTranslations?: Maybe<Scalars['Int']['output']>;
};

/** GraphQL type for Locale model. */
export type LocaleType = Node & {
  __typename?: 'LocaleType';
  /** Locale code (e.g., 'en', 'pl', 'de', 'en-US') */
  code: Scalars['String']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Whether this locale is available to users */
  isActive: Scalars['Boolean']['output'];
  /** Whether this is the default/fallback locale */
  isDefault: Scalars['Boolean']['output'];
  /** Language name in English (e.g., 'English', 'Polish') */
  name: Scalars['String']['output'];
  /** Language name in native language (e.g., 'English', 'Polski') */
  nativeName: Scalars['String']['output'];
  /** Right-to-left language (e.g., Arabic, Hebrew) */
  rtl: Scalars['Boolean']['output'];
  translationProgress?: Maybe<Scalars['Float']['output']>;
};

export type MarkReadAllNotificationsMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
};

export type MarkReadAllNotificationsMutationPayload = {
  __typename?: 'MarkReadAllNotificationsMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  hasUnreadNotifications?: Maybe<Scalars['Boolean']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
  unreadNotificationsCount?: Maybe<Scalars['Int']['output']>;
};

/** An enumeration. */
export enum MultitenancyActionLogActionTypeChoices {
  /** Activate */
  ACTIVATE = 'ACTIVATE',
  /** Bulk Delete */
  BULK_DELETE = 'BULK_DELETE',
  /** Bulk Update */
  BULK_UPDATE = 'BULK_UPDATE',
  /** Create */
  CREATE = 'CREATE',
  /** Deactivate */
  DEACTIVATE = 'DEACTIVATE',
  /** Delete */
  DELETE = 'DELETE',
  /** Import */
  IMPORT = 'IMPORT',
  /** Revoke */
  REVOKE = 'REVOKE',
  /** Settings Change */
  SETTINGS_CHANGE = 'SETTINGS_CHANGE',
  /** Sync */
  SYNC = 'SYNC',
  /** Update */
  UPDATE = 'UPDATE'
}

/** An enumeration. */
export enum MultitenancyActionLogActorTypeChoices {
  /** AI Agent */
  AI_AGENT = 'AI_AGENT',
  /** System (Import) */
  SYSTEM_IMPORT = 'SYSTEM_IMPORT',
  /** System (Migration) */
  SYSTEM_MIGRATION = 'SYSTEM_MIGRATION',
  /** System (Scheduled Task) */
  SYSTEM_SCHEDULED_TASK = 'SYSTEM_SCHEDULED_TASK',
  /** System (Sync) */
  SYSTEM_SYNC = 'SYSTEM_SYNC',
  /** User */
  USER = 'USER'
}

/** An enumeration. */
export enum MultitenancyActionLogExportStatusChoices {
  /** Completed */
  COMPLETED = 'COMPLETED',
  /** Failed */
  FAILED = 'FAILED',
  /** Pending */
  PENDING = 'PENDING',
  /** Processing */
  PROCESSING = 'PROCESSING'
}

/** An object with an ID */
export type Node = {
  /** The ID of the object */
  id: Scalars['ID']['output'];
};

export type NotificationConnection = {
  __typename?: 'NotificationConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<NotificationEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/**
 * GraphQL subscription for real-time notification updates.
 *
 * SECURITY: Ensures only authenticated users can subscribe to their own
 * notifications. The subscribe method verifies authentication and prevents
 * users from subscribing to other users' notification streams.
 */
export type NotificationCreatedSubscription = {
  __typename?: 'NotificationCreatedSubscription';
  notification?: Maybe<NotificationType>;
};

/** A Relay edge containing a `Notification` and its cursor. */
export type NotificationEdge = {
  __typename?: 'NotificationEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<NotificationType>;
};

export type NotificationType = Node & {
  __typename?: 'NotificationType';
  createdAt: Scalars['DateTime']['output'];
  data?: Maybe<Scalars['GenericScalar']['output']>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  issuer?: Maybe<UserType>;
  readAt?: Maybe<Scalars['DateTime']['output']>;
  type: Scalars['String']['output'];
  user?: Maybe<UserType>;
};

export type ObtainTokenMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  email: Scalars['String']['input'];
  password: Scalars['String']['input'];
};

export type ObtainTokenMutationPayload = {
  __typename?: 'ObtainTokenMutationPayload';
  access?: Maybe<Scalars['String']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  otpAuthToken?: Maybe<Scalars['String']['output']>;
  refresh?: Maybe<Scalars['String']['output']>;
};

export type OrganizationRoleConnection = {
  __typename?: 'OrganizationRoleConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<OrganizationRoleEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `OrganizationRole` and its cursor. */
export type OrganizationRoleEdge = {
  __typename?: 'OrganizationRoleEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<OrganizationRoleType>;
};

/** GraphQL type for OrganizationRole - custom roles per tenant. */
export type OrganizationRoleType = Node & {
  __typename?: 'OrganizationRoleType';
  color?: Maybe<RoleColor>;
  createdAt: Scalars['DateTime']['output'];
  /** Description of the role's purpose */
  description: Scalars['String']['output'];
  id: Scalars['ID']['output'];
  isOwnerRole?: Maybe<Scalars['Boolean']['output']>;
  isSystemRole?: Maybe<Scalars['Boolean']['output']>;
  memberCount?: Maybe<Scalars['Int']['output']>;
  /** Display name of the role */
  name: Scalars['String']['output'];
  permissions?: Maybe<Array<Maybe<PermissionType>>>;
  systemRoleType?: Maybe<SystemRoleType>;
  updatedAt: Scalars['DateTime']['output'];
};

export type PageCursor = {
  __typename?: 'PageCursor';
  cursor?: Maybe<Scalars['String']['output']>;
  isCurrent?: Maybe<Scalars['Boolean']['output']>;
  page?: Maybe<Scalars['Int']['output']>;
};

export type PageCursors = {
  __typename?: 'PageCursors';
  around?: Maybe<Array<Maybe<PageCursor>>>;
  first?: Maybe<PageCursor>;
  last?: Maybe<PageCursor>;
  next?: Maybe<PageCursor>;
  previous?: Maybe<PageCursor>;
};

/** The Relay compliant `PageInfo` type, containing data necessary to paginate this connection. */
export type PageInfo = {
  __typename?: 'PageInfo';
  /** When paginating forwards, the cursor to continue. */
  endCursor?: Maybe<Scalars['String']['output']>;
  /** When paginating forwards, are there more items? */
  hasNextPage: Scalars['Boolean']['output'];
  /** When paginating backwards, are there more items? */
  hasPreviousPage: Scalars['Boolean']['output'];
  /** When paginating backwards, the cursor to continue. */
  startCursor?: Maybe<Scalars['String']['output']>;
};

export type PasskeyConnection = {
  __typename?: 'PasskeyConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<PasskeyEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `Passkey` and its cursor. */
export type PasskeyEdge = {
  __typename?: 'PasskeyEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<PasskeyType>;
};

/** GraphQL type for passkeys. */
export type PasskeyType = Node & {
  __typename?: 'PasskeyType';
  authenticatorType: Scalars['String']['output'];
  createdAt: Scalars['DateTime']['output'];
  deviceType: Scalars['String']['output'];
  id: Scalars['ID']['output'];
  isActive: Scalars['Boolean']['output'];
  lastUsedAt?: Maybe<Scalars['DateTime']['output']>;
  /** User-provided name for this passkey */
  name: Scalars['String']['output'];
  transports: Scalars['JSONString']['output'];
  useCount: Scalars['Int']['output'];
};

export type PasswordResetConfirmationMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  /** New password */
  newPassword: Scalars['String']['input'];
  /** Token */
  token: Scalars['String']['input'];
  user: Scalars['String']['input'];
};

export type PasswordResetConfirmationMutationPayload = {
  __typename?: 'PasswordResetConfirmationMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type PasswordResetMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  /** User e-mail */
  email: Scalars['String']['input'];
};

export type PasswordResetMutationPayload = {
  __typename?: 'PasswordResetMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type PaymentMethodConnection = {
  __typename?: 'PaymentMethodConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<PaymentMethodEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `PaymentMethod` and its cursor. */
export type PaymentMethodEdge = {
  __typename?: 'PaymentMethodEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripePaymentMethodType>;
};

/** Categories for grouping permissions in the UI. */
export enum PermissionCategory {
  BILLING = 'BILLING',
  DASHBOARD = 'DASHBOARD',
  FEATURES = 'FEATURES',
  MEMBERS = 'MEMBERS',
  ORGANIZATION = 'ORGANIZATION',
  SECURITY = 'SECURITY'
}

export type PermissionConnection = {
  __typename?: 'PermissionConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<PermissionEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `Permission` and its cursor. */
export type PermissionEdge = {
  __typename?: 'PermissionEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<PermissionType>;
};

/** GraphQL type for Permission model - available permissions in the system. */
export type PermissionType = Node & {
  __typename?: 'PermissionType';
  /** Category for grouping (multitenancy or app-defined) */
  category?: Maybe<Scalars['String']['output']>;
  /** Optional description (app-defined categories only) */
  categoryDescription?: Maybe<Scalars['String']['output']>;
  /** Display label for the category */
  categoryLabel?: Maybe<Scalars['String']['output']>;
  /** Unique permission code (e.g., 'dashboard.projects.edit') */
  code: Scalars['String']['output'];
  /** Detailed description of what this permission allows */
  description: Scalars['String']['output'];
  id: Scalars['ID']['output'];
  /** System permissions cannot be deleted */
  isSystem: Scalars['Boolean']['output'];
  /** Human-readable name for display */
  name: Scalars['String']['output'];
  /** Order within category for UI display */
  sortOrder: Scalars['Int']['output'];
};

export type PublishTranslationsMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  localeCode: Scalars['String']['input'];
};

/** Publish translations for a locale to S3/CDN. */
export type PublishTranslationsMutationPayload = {
  __typename?: 'PublishTranslationsMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  message?: Maybe<Scalars['String']['output']>;
  success?: Maybe<Scalars['Boolean']['output']>;
  version?: Maybe<Scalars['String']['output']>;
};

export type Query = {
  __typename?: 'Query';
  _node?: Maybe<_Node>;
  activeSubscription?: Maybe<SubscriptionScheduleType>;
  allActionLogs?: Maybe<ActionLogConnection>;
  allCharges?: Maybe<ChargeConnection>;
  allContentfulDemoItemFavorites?: Maybe<ContentfulDemoItemFavoriteConnection>;
  allCrudDemoItems?: Maybe<CrudDemoItemConnection>;
  allDocumentDemoItems?: Maybe<DocumentDemoItemConnection>;
  allNotifications?: Maybe<NotificationConnection>;
  allOrganizationRoles?: Maybe<OrganizationRoleConnection>;
  allPaymentMethods?: Maybe<PaymentMethodConnection>;
  allPermissions?: Maybe<PermissionConnection>;
  allSubscriptionPlans?: Maybe<StripePriceConnection>;
  allTenants?: Maybe<TenantConnection>;
  appConfig?: Maybe<AppConfig>;
  appConfigCollection?: Maybe<AppConfigCollection>;
  asset?: Maybe<Asset>;
  assetCollection?: Maybe<AssetCollection>;
  /** Get all available models for a specific module */
  availableBackupModels?: Maybe<Array<Maybe<BackupModelType>>>;
  /** Get all available backup modules */
  availableBackupModules?: Maybe<Array<Maybe<BackupModuleType>>>;
  /** Get all active locales */
  availableLocales?: Maybe<Array<Maybe<LocaleType>>>;
  /** Get backup configuration for a tenant */
  backupConfig?: Maybe<BackupConfigType>;
  /** Tenant members who have backup.manage permission (for email recipients) */
  backupEligibleRecipients?: Maybe<Array<Maybe<TenantMembershipType>>>;
  /** Get backup records for a tenant */
  backupRecords?: Maybe<BackupRecordConnection>;
  charge?: Maybe<StripeChargeType>;
  crudDemoItem?: Maybe<CrudDemoItemType>;
  currentUser?: Maybe<CurrentUserType>;
  /** Get all organization roles for the current user in a tenant */
  currentUserOrganizationRoles?: Maybe<Array<Maybe<OrganizationRoleType>>>;
  /** Get all permission codes for the current user in a tenant */
  currentUserPermissions?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
  /** Get the default locale */
  defaultLocale?: Maybe<LocaleType>;
  demoItem?: Maybe<DemoItem>;
  demoItemCollection?: Maybe<DemoItemCollection>;
  entryCollection?: Maybe<EntryCollection>;
  hasUnreadNotifications?: Maybe<Scalars['Boolean']['output']>;
  /** Get translation progress for all locales */
  localeProgress?: Maybe<Array<Maybe<LocaleProgressType>>>;
  /** Every app that has used SigmaRail as the current person, last used first. */
  myConnectedApps: Array<ConnectedAppType>;
  myDevices?: Maybe<UserDeviceConnection>;
  myPasskeys?: Maybe<PasskeyConnection>;
  mySessions?: Maybe<SsoSessionConnection>;
  node?: Maybe<Node>;
  organizationRole?: Maybe<OrganizationRoleType>;
  paymentIntent?: Maybe<StripePaymentIntentType>;
  /** Get restore records for a tenant */
  restoreRecords?: Maybe<RestoreRecordConnection>;
  /** Read one view of a version 3 backtest (ADR 0061 rule 4): view is overview, universe, alpha, portfolio, risk, execution, series or trade. Every view except series and trade returns at most 260 sessions per read from the session from or the cursor through to, optionally only for tickers. The series view covers the whole run in one read, without pages. For each session returned it gives the strategy's equity in dollars; the total return of the strategy and of the benchmark, each as a line starting at 100; the drawdown of each; the share of equity invested; and whether the strategy's risk switch (its market regime) was on, as the run recorded it for that session. Drawdowns and the share invested are fractions (0.12 = 12%). A run of up to 1,000 sessions returns every session. A longer run is shortened to at most 1,000 sessions, which always include the first and last sessions and every line's highs, lows and deepest drawdown. The answer says how many sessions the run has, how many are drawn, and whether it was shortened. In a shortened run, don't count sessions or risk switch changes from the rows, because some sessions are left out. A risk switch the run didn't record is unknown, not off, and the answer says so. The trade view explains one trade of a backtest: pass one ticker, and the session of the trade's first fill as entrySession. It returns what the run recorded, in order: the screen, the Alpha rule, the Portfolio target and any limit that cut it, the orders and fills, each stop change, and what closed the trade. Weights are fractions of equity (0.12 = 12%); slippage is in dollars and in basis points. "Not recorded" means the run didn't keep the value, "No value" means the run recorded it as missing, and "Not checked" means the rule was skipped, with why. Studio and SigmaRail MCP both read runs through it. A paper deployment's sessions read the same way with run "paper:<deploymentId>" (ADR 0099 rule 6), as each session's record in sigmarailLiveDeployment gives it. */
  runFacts?: Maybe<Scalars['GenericScalar']['output']>;
  scimTokens?: Maybe<ScimTokenConnection>;
  /** The stored brokerage accounts with their value per session, cash and holdings. Only the owner of the workspace the accounts belong to gets them. A null figure is unknown, not zero. */
  sigmarailAccounts?: Maybe<SigmaRailAccounts>;
  /** Compare two finished backtests of one workspace. Read differences first: it says in sentences which sessions the runs share, and how their strategy, version, period, costs, benchmark and starting cash differ. shared_sessions covers only the sessions both runs have: how many, the first and last, and for each run its total return, its max drawdown and its line, which starts at 100 from the run's equity just before the first shared session. Returns and drawdowns there are fractions (0.12 = 12%), and max drawdown is measured from each session's close. run_a, run_b and diff cover each whole run: diff gives run A's value, run B's value and B minus A, so when the periods differ its figures aren't like for like. When the runs can't be compared, or one isn't finished, reason says why and shared_sessions has no figures; go by reason, not by error. */
  sigmarailBacktestCompare?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read one tenant-owned backtest job, its progress snapshot and its document's schedule (Trade at the open or Trade at the close). strategy_content_saved_at is when the job's version (strategy_content_hash) was first saved, in UTC (ISO 8601), or null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7). */
  sigmarailBacktestJob?: Maybe<Scalars['GenericScalar']['output']>;
  /** List AppTension-owned backtest jobs for the active tenant, each with its document's schedule and title. */
  sigmarailBacktestJobs?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read the LEAN order events of a tenant-owned backtest run: submissions, fills and fees. */
  sigmarailBacktestOrderEvents?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read the analytical report for a backtest run owned by the active tenant. */
  sigmarailBacktestReport?: Maybe<Scalars['GenericScalar']['output']>;
  /** List tenant-owned backtest runs, their stored result summaries and each document's schedule. strategy_content_saved_at is when each run's version (strategy_content_hash) was first saved, in UTC (ISO 8601), or null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7). */
  sigmarailBacktestRuns?: Maybe<Scalars['GenericScalar']['output']>;
  /** List registered SigmaRail fields with stable IDs, owners, physical columns, and types. */
  sigmarailCatalogColumns?: Maybe<Scalars['GenericScalar']['output']>;
  /** Describe one SigmaRail dataset by stable ID or physical table name. */
  sigmarailCatalogEntity?: Maybe<Scalars['GenericScalar']['output']>;
  /** List declared SigmaRail join relationships, optionally filtered by source and destination. */
  sigmarailCatalogJoinPaths?: Maybe<Scalars['GenericScalar']['output']>;
  /** List schema-registered SigmaRail datasets and declared join relationships. */
  sigmarailCatalogTables?: Maybe<Scalars['GenericScalar']['output']>;
  /** Describe one registered dataset and its stable selectable field IDs. */
  sigmarailCoreDataset?: Maybe<Scalars['GenericScalar']['output']>;
  /** List schema-registered SigmaRail datasets, grains, time semantics, and lineage roots. */
  sigmarailCoreDatasets?: Maybe<Scalars['GenericScalar']['output']>;
  /** Execute a bounded read-only DataQueryV1 AST. The query's select list determines the returned row fields; field IDs, joins, expressions, date bounds, and limits are validated against SigmaRail's canonical schema. */
  sigmarailCoreQuery?: Maybe<Scalars['GenericScalar']['output']>;
  /** Return the canonical DataQueryV1 JSON schema for authoring bounded queries. */
  sigmarailCoreQuerySchema?: Maybe<Scalars['GenericScalar']['output']>;
  /** The names the word at character caret of a version 3 expression's text could be, at its place in a strategy document, without saving. site is as sigmarailExpressionParse takes it. Returns {word, suggestions}: word is the [start, end) characters a suggestion replaces, or null when the caret is not on a name, such as inside a quoted value or on a number; each suggestion has text, its exact spelling to put in place of the word, and ns, name, title and meaning. At most 8, names whose spelling starts with the word first. */
  sigmarailExpressionComplete?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read one version 3 expression written as text and check it at its place in a strategy document, without saving. site is the place: universe.query.where, universe.query.limit, universe.query.fields.<name>, universe.query.order_by[<i>].expr or <slot>.rules[<i>].when. Returns {tree, result_type, diagnostics, sentence}: tree is the expression as the document stores it, or null when the text does not read; result_type is bool, number or string, or null when it can't be typed; each diagnostic has code, path, message and span, the [start, end) characters of the text it is about; sentence is the expression in words, as the strategy's own rows describe it, or null unless there are no diagnostics. The check is the one a save runs at that place; no diagnostics means the expression passes it. */
  sigmarailExpressionParse?: Maybe<Scalars['GenericScalar']['output']>;
  /** Write one stored version 3 expression as text, without changing it. Returns {writable, text, reason}: when writable is true, text reads back as exactly the same expression; when it is false, the expression has no text form and reason says why. Show such an expression read-only and don't rewrite it. */
  sigmarailExpressionPrint?: Maybe<Scalars['GenericScalar']['output']>;
  /** The glossary of strategy concepts (ADR 0083): {entries: [{id, term, definition, records, fields, see_also, example?}]}. Each entry defines one concept, such as insight, target, R, data date or a run-result word, in plain sentences, with the accepted records that decide it, the fields and actions that express it, and related entry ids. */
  sigmarailGlossary?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read one tenant-owned deployment and its latest analytical account snapshot. configuration holds what the deployment started with, written once: starting_cash, account_type, start_session (the first weekday it can trade on; LEAN passes over a market holiday), benchmark and costs (the approval run's), code_revision and lean_image; one nobody recorded is left out. The snapshot may lag the broker/runtime mark; its timestamp is returned separately. A paper deployment also returns its newest 50 alerts ({at, source, kind, message, ticker, session}, from the engine and the paper runner) and skipped sessions ({session, reason}), newest first, read from its monitor folder; paper_record says whether that folder was available, not_started or unavailable. It also returns sessions ({session, skipped, reason, record}; record holds the runFacts run, from and to that open the session's record), open_positions, next_session, null when not yet reported, and clock_skew_seconds: how many seconds this server's clock is ahead of a public time server's (negative when behind), at the runner's last check. It is null when there was no check yet or the time server gave no usable answer. ended, holds_slot, holds_account, sale_pending, can_start and can_sell are the backend's own answers, from the functions that admit requests (ADR 0103): the runner reported the deployment ended (no engine runs; a start opens it again); holds a slot; holds a paper account at a broker (false for a deployment with its own simulated account); a stop_and_liquidate the runner hasn't reported on; and whether a start or a stop_and_liquidate by the asking user would pass the checks that read no warehouse (the promotion gate's verdict is apart). sell_refused is null while can_sell is true, and otherwise {code, message}: already_sold or not_allowed, and why in a sentence. Read them; never rebuild them from runner_status. starting_cash (US dollars) and account_type (cash or margin) are what the person who started the deployment stated for its simulated account, not what it holds today; each is null when not on record. version_check is null, or {code, message} for a deployment holding a slot whose version a new start would now be refused for: validator_rejected or validator_accept_missing (the start gate's version checks, read only; an owner override clears a rejection, a later accept doesn't). It keeps running until stopped. strategy_content_saved_at is when the deployment's version was first saved, in UTC (ISO 8601), or null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7). */
  sigmarailLiveDeployment?: Maybe<Scalars['GenericScalar']['output']>;
  /** List live and paper deployments owned by the active tenant, with strategy version, approval run, environment, lifecycle state, and timestamps. ended, holds_slot, holds_account, sale_pending, can_start and can_sell are the backend's own answers, from the functions that admit requests (ADR 0103): the runner reported the deployment ended (no engine runs; a start opens it again); holds a slot; holds a paper account at a broker (false for a deployment with its own simulated account); a stop_and_liquidate the runner hasn't reported on; and whether a start or a stop_and_liquidate by the asking user would pass the checks that read no warehouse (the promotion gate's verdict is apart). sell_refused is null while can_sell is true, and otherwise {code, message}: already_sold or not_allowed, and why in a sentence. Read them; never rebuild them from runner_status. starting_cash (US dollars) and account_type (cash or margin) are what the person who started the deployment stated for its simulated account, not what it holds today; each is null when not on record. version_check is null, or {code, message} for a deployment holding a slot whose version a new start would now be refused for: validator_rejected or validator_accept_missing (the start gate's version checks, read only; an owner override clears a rejection, a later accept doesn't). It keeps running until stopped. strategy_content_saved_at is when the deployment's version was first saved, in UTC (ISO 8601), or null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7). */
  sigmarailLiveDeployments?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read a bounded historical series of daily live account snapshots for one tenant-owned deployment. This is analytical reporting, not a broker control surface. */
  sigmarailLivePerformance?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read the market-regime and allocation context for one session date. */
  sigmarailMarketRegime?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read how the market's sectors, industries or stocks have done against the whole market, week by week. level is sector, industry or stock. weeks is how many weekly points to return, from 1 to 28; 28 when left out. sessions lists the trading days, oldest first, one every 5 trading days back from as_of, the latest stored day on or before asOfDate. Each row has one strength and one change for each of them. strength is the 5-day average of the row's running return against the market, as a percentage above or below its own 50-day average, and change is its change over 10 trading days, in percentage points. An unknown figure is null. Groups with fewer than 5 stocks on as_of are left out. */
  sigmarailMarketRotation?: Maybe<Scalars['GenericScalar']['output']>;
  /** Count a version 3 query's conditions on every session from start to end. For each condition: left, the rows that pass it and every condition before it; alone, the rows only it removes; unknown, the rows where it can't be judged. For the query: scanned, matched, members (matched, capped by its limit) and cut (the rows the limit removes). The answer opens with a summary over the range, then a series in bucket (session to year; by default the finest with at most 260 points), each point with its mean, least and most and its sessions. Give params and defs, a strategy's parameter values and definitions, when the query reads them. Give base, another query, to count it on the same sessions. With groupBy sector, matched and members are also counted per sector on each session. A range that can't be counted within the time or memory limit is refused, and nothing partial is returned: choose a shorter range. */
  sigmarailQueryConditionCounts?: Maybe<Scalars['GenericScalar']['output']>;
  /** Run a version 3 Universe query (type query, version 3) for the session asOf, as a run does. Returns rows (exactly the query's fields, members after its limit), count (the rows returned), total (the rows that pass where, before the limit, so counts compare across sessions without paging) and sql_hash. params gives the query's param values. An invalid query returns code invalid_universe_query with diagnostics, each a code, path and message. Read-only. The schema 1 and 2 forms stay on sigmarailScreenPreview's spec, read-only (ADR 0025). */
  sigmarailQueryPreview?: Maybe<Scalars['GenericScalar']['output']>;
  /** Check authenticated tenant access, effective permission codes, and read-only ClickHouse coverage for the latest price and market-context sessions. Returns actionable status codes; an unavailable dataset is never represented as a zero-valued market result. */
  sigmarailReadiness?: Maybe<Scalars['GenericScalar']['output']>;
  /** Explain the regime allocation for a ticker and session date, optionally for a named policy. */
  sigmarailRegimeAllocation?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compare market breadth and regime allocation aggregates across two date windows. */
  sigmarailRegimeComparePeriods?: Maybe<Scalars['GenericScalar']['output']>;
  /** Evaluate the daily market entry gate from the canonical SigmaRail rule set. */
  sigmarailRegimeEntryGate?: Maybe<Scalars['GenericScalar']['output']>;
  /** Rank a supplied list of already-passing tickers using SigmaRail regime and alpha context. */
  sigmarailRegimeRankCandidates?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compute the market-regime transition weight for a session date and base weight. */
  sigmarailRegimeTransitionWeight?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compile a canonical UniverseQueryV1 AST into parameterized SigmaRail SQL without executing it. */
  sigmarailScreenCompile?: Maybe<Scalars['GenericScalar']['output']>;
  /** Run one built-in screen's version 3 query on asOf, the data date, as a strategy's Universe runs it. preset is a built-in screen's id (default leaders). Returns the screen's id and query, and its members on that date: at most limit rows (1 to 100, default 50), with count, the members the query keeps, and total, the stocks that pass its conditions before its limit. A date with no screener rows returns no rows. */
  sigmarailScreenPresetPreview?: Maybe<Scalars['GenericScalar']['output']>;
  /** List the built-in screens. Each has its id, title, description, status (active or deprecated) and query: its version 3 query, the same object as a strategy's Universe query. */
  sigmarailScreenPresets?: Maybe<Scalars['GenericScalar']['output']>;
  /** Pass exactly one of spec or document. With spec: run a bounded point-in-time UniverseQueryV1 screen; returned row fields follow the AST select list. With document (a version 3 strategy document): the funnel of its Universe where on asOf from one live screener scan (ADR 0054 rule 3). For each line of a top-level all, in order: the rows left after it, the rows it alone removes, whether it is redundant, and its true, false and unknown counts; plus rows scanned, rows matched and members after the limit. */
  sigmarailScreenPreview?: Maybe<Scalars['GenericScalar']['output']>;
  /** Inspect canonical screener AST stage prefixes using the bounded layers, asof, range, or diff probe. */
  sigmarailScreenProbe?: Maybe<Scalars['GenericScalar']['output']>;
  /** Return the canonical UniverseQueryV1 schema used to author screener ASTs. */
  sigmarailScreenSchema?: Maybe<Scalars['GenericScalar']['output']>;
  /** Summarize point-in-time universe membership by sector over a bounded date range. */
  sigmarailScreenSectorRange?: Maybe<Scalars['GenericScalar']['output']>;
  /** A Screens screen or built-in template (universe_query_v1, version 1 or 2) as a version 3 Universe query, the answer Use in strategy reads (ADR 0071 rule 7): {usable: true, query}, or {usable: false, code, reason, field, place} naming the field and its place (filter 2, second sort key, the limit). Read-only. */
  sigmarailScreenToV3Query?: Maybe<Scalars['GenericScalar']['output']>;
  /** Read the latest or point-in-time price, trend, and relative-strength snapshot for one stock from SigmaRail's read-only daily dataset. The result reports its actual asOfDate, requestedAsOfDate, availabilityStatus, and latestAvailableDate; historical requests may resolve to the latest prior available session. */
  sigmarailStockSnapshot?: Maybe<SigmaRailStockSnapshot>;
  /** One stock's facts, filed periods and price bars for one session. A null value is unknown, not zero. A part that couldn't be loaded is null and has its own error. */
  sigmarailStockSummary?: Maybe<SigmaRailStockSummary>;
  /** Start here to write a version 3 strategy. Everything a version 3 document can contain: the five slots and the actions each allows, expression nodes, and fields with their types and descriptions. Each slot also gives the question it answers, its profile (what it does, what its rules can use, its capabilities and outputs with their records, and how its rules run), which also says what SigmaRail does in it on its own. decision_timeline gives, for each schedule.decide value, one decision session step by step: the data read and when it is cut, the decision, when orders are sent, when each order type fills and where stops are checked, for backtest, paper and live, with every way paper differs from the backtest and the record that allows it. requirements lists each requirement's id, slot, text and records: what a strategy may leave out or leave unused, and what happens then. Validate, save and edit say which ones a strategy meets. They are notes, not errors, and never block. Then validate, save or edit, submit a backtest, read its job, report and run facts, and compare runs. */
  sigmarailStrategyAuthoring?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compile a validated SigmaRail PipelineDocument into the LEAN-compatible runtime spec. */
  sigmarailStrategyCompilePipeline?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compile a canonical PortfolioDocument AST into a LEAN-compatible strategy spec. */
  sigmarailStrategyCompilePortfolio?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compile a named canonical strategy preset to its LEAN-compatible spec. */
  sigmarailStrategyCompilePreset?: Maybe<Scalars['GenericScalar']['output']>;
  /** Compose a canonical PipelineDocument from a strategy preset and setup recipe IDs. */
  sigmarailStrategyComposeDocument?: Maybe<Scalars['GenericScalar']['output']>;
  /** Decompile a LEAN-compatible strategy spec into its editable canonical PipelineDocument AST. */
  sigmarailStrategyDecompilePipeline?: Maybe<Scalars['GenericScalar']['output']>;
  /** Decompile a LEAN-compatible portfolio spec into an editable PortfolioDocument AST. */
  sigmarailStrategyDecompilePortfolio?: Maybe<Scalars['GenericScalar']['output']>;
  /** Legacy schema 2, not for version 3 strategies: a slot-level diff between two schema 2 pipeline or compiled strategy specs. */
  sigmarailStrategyDiff?: Maybe<Scalars['GenericScalar']['output']>;
  /** A strategy's Risk sign-offs, Validator review decisions and owner overrides (ADR 0036, 0037), newest first. versions lists, per content hash, the sign-off that stands (none withdrawn), the Validator review decision that stands (a rejection no owner override names, else the latest decision) and whether an owner override covers a rejection. Each record, withdrawal and override gives recorded_at and recorded_by (the member's name, else their email) beside its declared label. contentHash narrows it to one version. A run counts as evidence only if a sign-off stood on its version when it was admitted; backtest job, run and report reads give each run's evidence. versions[].saved_at and current_saved_at are when that version was first saved, in UTC (ISO 8601), or null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7). reviews is the Risk review and the Validator review of the version contentHash names, or of the current saved version without it: {area, title, passed, code, message, next, actor, recorded}, area being risk or validator. code, next and actor are null when it passes. actor is who takes the next step: risk_review, validator_review or you. recorded is {at, by} for the sign-off, decision or owner override that stands on the version, or null. title, message and next are words to show, never to match. reviews is empty when contentHash is not a saved version of the strategy (ADR 0103). */
  sigmarailStrategyEvidence?: Maybe<Scalars['GenericScalar']['output']>;
  /** The worked version 3 strategy examples, in display order. Each has its id, name, a one-sentence description and its complete document, to copy into a new strategy. Read-only. */
  sigmarailStrategyExamples?: Maybe<Scalars['GenericScalar']['output']>;
  /** Legacy schema 2, not for version 3 strategies: the schema 2 semantic factors and their field mappings. Version 3 fields are in sigmarailStrategyAuthoring. */
  sigmarailStrategyFactors?: Maybe<Scalars['GenericScalar']['output']>;
  /** Validate a PipelineDocument and report runtime-contract errors and warnings. */
  sigmarailStrategyLint?: Maybe<Scalars['GenericScalar']['output']>;
  /** The method catalog: ready-made rules for the five slots. Each method says what it does, which slots it fills, its settings with their starting values, the methods it needs first, and the Universe fields it reads. Filter by slot or by id. Naming ids also returns the operations each method would apply. A method marked unverified has no checked source. Read-only. */
  sigmarailStrategyMethods?: Maybe<Scalars['GenericScalar']['output']>;
  /** Return the canonical SigmaRail PipelineDocument JSON schema for strategy authoring. */
  sigmarailStrategyPipelineSchema?: Maybe<Scalars['GenericScalar']['output']>;
  /** Return the canonical PortfolioDocument schema for portfolio strategy authoring. */
  sigmarailStrategyPortfolioSchema?: Maybe<Scalars['GenericScalar']['output']>;
  /** List canonical position-field bindings available to strategy expressions. */
  sigmarailStrategyPositionFields?: Maybe<Scalars['GenericScalar']['output']>;
  /** List canonical built-in SigmaRail strategy presets. */
  sigmarailStrategyPresets?: Maybe<Scalars['GenericScalar']['output']>;
  /** Load one tenant-owned or shared strategy record with its canonical AST and lineage. */
  sigmarailStrategySavedSpec?: Maybe<Scalars['GenericScalar']['output']>;
  /** List strategies saved in the active tenant, limited to records visible to the signed-in user. */
  sigmarailStrategySavedSpecs?: Maybe<Scalars['GenericScalar']['output']>;
  /** List canonical setup recipe packs used to compose strategy PipelineDocuments. */
  sigmarailStrategySetupRecipes?: Maybe<Scalars['GenericScalar']['output']>;
  /**
   * Try edit operations on a version 3 strategy without saving anything. Give either irId with expectedHash, to try them on a saved strategy, or document, to try them on a document you hold. The operations and the checks are the ones sigmarailEditStrategy uses. saved is always false.
   *
   * changes has one entry for each part of the strategy that differs between before and after: item names the part, and title is its name as Studio shows it, or null when it has none; change is added, removed, changed or moved; before and after are the part's value on each side, always as stored; unit says how to read them, and display how to show them to a person (percent_of_equity: 0.08 is shown as 8% of equity), each null when the part has none; and described gives the same in plain words. moved is used only when a slot's rules are in a different order. A null description means that side has no such part, or the part could not be described; the values are still given, and it never means the part is unchanged. An empty changes list means the operations change nothing.
   *
   * operation_indexes lists, for each entry, the positions in operations, counted from 0, of the operations that changed that part. An operation that adds, removes or moves a rule is listed on that rule's entry, if the rule has one, and on the slot's rule order entry, if there is one and the rule is in the slot both before and after. If neither lists it, it is listed on every rule added to that slot. For a rule added to a slot that then holds other rules, described has a second line, with the path of the slot's rule order: the slot's rules in order after the change. name is the strategy's name before the change.
   *
   * checks_before and checks_after each hold the diagnostics, runnable and requirements that Validate returns, for the strategy as it is and as it would be. Each requirement also has text. It is written for a requirement that isn't met, and says what the strategy leaves out and what then happens. Where met is true it does not describe the strategy. An empty requirements list means the strategy was not checked for them, never that it meets them all. base_hash is the content hash of the saved version the operations were applied to, or null for a document; after_hash is the content hash the result would have if saved. Set includeDocument to also get the resulting document. Read-only.
   */
  sigmarailStrategyTryEdit?: Maybe<Scalars['GenericScalar']['output']>;
  /** Validate a version 3 strategy document without saving it. Returns the diagnostics Save would return, runnable (no diagnostics), and each rule's and expression's description. Needs no irId or hash. A broken outline comes back as invalid_outline diagnostics; schema 2 as unsupported_version. Also returns requirements: [{id, met, paths}], notes on what the strategy leaves out or leaves unused, with the rules or actions each is about. A requirement that isn't met never changes runnable and never blocks a save or a run. Read each one's text by its id in GetSigmaRailStrategyAuthoring, and tell the user what it says before changing the strategy for it: it may be what they want. An empty requirements list means the strategy was not checked for them, never that it meets them all. */
  sigmarailStrategyValidate?: Maybe<Scalars['GenericScalar']['output']>;
  /** Validate a versioned SigmaRail PipelineDocument AST using the canonical strategy package. */
  sigmarailStrategyValidatePipeline?: Maybe<Scalars['GenericScalar']['output']>;
  /** Load one installed screener or strategy template, including its canonical AST body. Strategy templates are legacy schema 2 presets that cannot be saved or run. */
  sigmarailTemplate?: Maybe<Scalars['GenericScalar']['output']>;
  /** List installed screener and strategy templates from the canonical SigmaRail catalog. Strategy templates are legacy schema 2 presets that cannot be saved or run. Each row's usable_in_strategy is {usable: true, query} with a screener template's version 3 query, or {usable: false, code, reason, field, place} for a strategy template, which is never usable, and for a screener template with no definition yet. */
  sigmarailTemplates?: Maybe<Scalars['GenericScalar']['output']>;
  /** Members after the Universe rules for a version 3 document as edited (ADR 0097): the run's own Universe step on the query's rows, every screener session of the window, served in calendar buckets with members_after_rules mean, min and max beside the query's members (labelled mean over sessions). members gives each query row on asOf (a data date, default the last session): included, the matched rules with their effects, and every rule's status. Refused, with a reason, when the Universe has Check problems, a Universe rule has once, or the window is over 260 sessions. A preview, not a run. */
  sigmarailUniverseAfterRules?: Maybe<Scalars['GenericScalar']['output']>;
  /** Stored facts of a version 3 document's Universe query (ADR 0051-0053): members, entries, exits, the equal-weight return, sector shares and rs_rating quantiles per calendar bucket (session, week, month, quarter or year; default: the finest with at most 260 points). stored is false until the query's mask is registered and backfilled. */
  sigmarailUniverseFacts?: Maybe<Scalars['GenericScalar']['output']>;
  ssoAuditLogs?: Maybe<SsoAuditLogConnection>;
  ssoConnection?: Maybe<SsoConnectionType>;
  ssoConnections?: Maybe<SsoConnectionConnection>;
  ssoDiscover?: Maybe<SsoDiscoveryResultType>;
  tenant?: Maybe<TenantType>;
  tenantPasskeys?: Maybe<Array<Maybe<TenantPasskeyType>>>;
  /** Get translation sync status (admin only) */
  translationSyncStatus?: Maybe<TranslationSyncStatusType>;
  unreadNotificationsCount?: Maybe<Scalars['Int']['output']>;
};


export type Query_NodeArgs = {
  id: Scalars['ID']['input'];
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
};


export type QueryActiveSubscriptionArgs = {
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryAllActionLogsArgs = {
  actionType?: InputMaybe<Scalars['String']['input']>;
  actorEmail?: InputMaybe<Scalars['String']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  entityType?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  fromDatetime?: InputMaybe<Scalars['DateTime']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
  toDatetime?: InputMaybe<Scalars['DateTime']['input']>;
};


export type QueryAllChargesArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryAllContentfulDemoItemFavoritesArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryAllCrudDemoItemsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryAllDocumentDemoItemsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryAllNotificationsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryAllOrganizationRolesArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QueryAllPaymentMethodsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryAllPermissionsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  category?: InputMaybe<PermissionCategory>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryAllSubscriptionPlansArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryAllTenantsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryAppConfigArgs = {
  id: Scalars['String']['input'];
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
};


export type QueryAppConfigCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  order?: InputMaybe<Array<InputMaybe<AppConfigOrder>>>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
  where?: InputMaybe<AppConfigFilter>;
};


export type QueryAssetArgs = {
  id: Scalars['String']['input'];
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
};


export type QueryAssetCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  order?: InputMaybe<Array<InputMaybe<AssetOrder>>>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
  where?: InputMaybe<AssetFilter>;
};


export type QueryAvailableBackupModelsArgs = {
  moduleId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QueryAvailableBackupModulesArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QueryBackupConfigArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QueryBackupEligibleRecipientsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QueryBackupRecordsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QueryChargeArgs = {
  id?: InputMaybe<Scalars['ID']['input']>;
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryCrudDemoItemArgs = {
  id?: InputMaybe<Scalars['ID']['input']>;
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryCurrentUserOrganizationRolesArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QueryCurrentUserPermissionsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QueryDemoItemArgs = {
  id: Scalars['String']['input'];
  locale?: InputMaybe<Scalars['String']['input']>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
};


export type QueryDemoItemCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  order?: InputMaybe<Array<InputMaybe<DemoItemOrder>>>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
  where?: InputMaybe<DemoItemFilter>;
};


export type QueryEntryCollectionArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  locale?: InputMaybe<Scalars['String']['input']>;
  order?: InputMaybe<Array<InputMaybe<EntryOrder>>>;
  preview?: InputMaybe<Scalars['Boolean']['input']>;
  skip?: InputMaybe<Scalars['Int']['input']>;
  where?: InputMaybe<EntryFilter>;
};


export type QueryMyDevicesArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryMyPasskeysArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryMySessionsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
};


export type QueryNodeArgs = {
  id: Scalars['ID']['input'];
};


export type QueryOrganizationRoleArgs = {
  id: Scalars['ID']['input'];
};


export type QueryPaymentIntentArgs = {
  id?: InputMaybe<Scalars['ID']['input']>;
  tenantId?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryRestoreRecordsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QueryRunFactsArgs = {
  cursor?: InputMaybe<Scalars['String']['input']>;
  entrySession?: InputMaybe<Scalars['String']['input']>;
  from?: InputMaybe<Scalars['String']['input']>;
  run: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
  tickers?: InputMaybe<Array<Scalars['String']['input']>>;
  to?: InputMaybe<Scalars['String']['input']>;
  view: Scalars['String']['input'];
};


export type QueryScimTokensArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailAccountsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailBacktestCompareArgs = {
  runIdA: Scalars['String']['input'];
  runIdB: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailBacktestJobArgs = {
  jobId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailBacktestJobsArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  status?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailBacktestOrderEventsArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  runId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailBacktestReportArgs = {
  runId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailBacktestRunsArgs = {
  irId?: InputMaybe<Scalars['String']['input']>;
  limit?: InputMaybe<Scalars['Int']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCatalogColumnsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCatalogEntityArgs = {
  entity: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCatalogJoinPathsArgs = {
  fromEntity?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
  toEntity?: InputMaybe<Scalars['String']['input']>;
};


export type QuerySigmarailCatalogTablesArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCoreDatasetArgs = {
  datasetId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCoreDatasetsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCoreQueryArgs = {
  query: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailCoreQuerySchemaArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailExpressionCompleteArgs = {
  caret: Scalars['Int']['input'];
  document: Scalars['GenericScalar']['input'];
  site: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
  text: Scalars['String']['input'];
};


export type QuerySigmarailExpressionParseArgs = {
  document: Scalars['GenericScalar']['input'];
  site: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
  text: Scalars['String']['input'];
};


export type QuerySigmarailExpressionPrintArgs = {
  expression: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailGlossaryArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailLiveDeploymentArgs = {
  deploymentId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailLiveDeploymentsArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  status?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailLivePerformanceArgs = {
  days?: InputMaybe<Scalars['Int']['input']>;
  deploymentId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailMarketRegimeArgs = {
  asOfDate: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailMarketRotationArgs = {
  asOfDate: Scalars['String']['input'];
  level: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
  weeks?: InputMaybe<Scalars['Int']['input']>;
};


export type QuerySigmarailQueryConditionCountsArgs = {
  base?: InputMaybe<Scalars['GenericScalar']['input']>;
  bucket?: InputMaybe<Scalars['String']['input']>;
  defs?: InputMaybe<Scalars['GenericScalar']['input']>;
  end: Scalars['String']['input'];
  groupBy?: InputMaybe<Scalars['String']['input']>;
  params?: InputMaybe<Scalars['GenericScalar']['input']>;
  query: Scalars['GenericScalar']['input'];
  start: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailQueryPreviewArgs = {
  asOf: Scalars['String']['input'];
  params?: InputMaybe<Scalars['GenericScalar']['input']>;
  query: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailReadinessArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailRegimeAllocationArgs = {
  asOfDate: Scalars['String']['input'];
  policyName?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
  ticker?: InputMaybe<Scalars['String']['input']>;
};


export type QuerySigmarailRegimeComparePeriodsArgs = {
  focusEnd: Scalars['String']['input'];
  focusStart: Scalars['String']['input'];
  referenceEnd: Scalars['String']['input'];
  referenceStart: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailRegimeEntryGateArgs = {
  asOfDate: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailRegimeRankCandidatesArgs = {
  asOfDate: Scalars['String']['input'];
  passingTickers: Array<InputMaybe<Scalars['String']['input']>>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailRegimeTransitionWeightArgs = {
  asOfDate: Scalars['String']['input'];
  baseWeight?: InputMaybe<Scalars['Float']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenCompileArgs = {
  spec: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenPresetPreviewArgs = {
  asOf: Scalars['String']['input'];
  limit?: InputMaybe<Scalars['Int']['input']>;
  preset?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenPresetsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenPreviewArgs = {
  asOf: Scalars['String']['input'];
  document?: InputMaybe<Scalars['GenericScalar']['input']>;
  spec?: InputMaybe<Scalars['GenericScalar']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenProbeArgs = {
  input: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenSchemaArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenSectorRangeArgs = {
  endDate: Scalars['String']['input'];
  spec: Scalars['GenericScalar']['input'];
  startDate: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailScreenToV3QueryArgs = {
  spec: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStockSnapshotArgs = {
  asOfDate?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
  ticker: Scalars['String']['input'];
};


export type QuerySigmarailStockSummaryArgs = {
  asOfDate?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
  ticker: Scalars['String']['input'];
};


export type QuerySigmarailStrategyAuthoringArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyCompilePipelineArgs = {
  pipeline: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyCompilePortfolioArgs = {
  portfolio: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyCompilePresetArgs = {
  presetId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyComposeDocumentArgs = {
  presetId?: InputMaybe<Scalars['String']['input']>;
  setupRecipeIds?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyDecompilePipelineArgs = {
  spec: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyDecompilePortfolioArgs = {
  spec: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyDiffArgs = {
  specA: Scalars['GenericScalar']['input'];
  specB: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyEvidenceArgs = {
  contentHash?: InputMaybe<Scalars['String']['input']>;
  irId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyExamplesArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyFactorsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyLintArgs = {
  pipeline: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyMethodsArgs = {
  ids?: InputMaybe<Array<Scalars['String']['input']>>;
  slot?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyPipelineSchemaArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyPortfolioSchemaArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyPositionFieldsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyPresetsArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategySavedSpecArgs = {
  irId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategySavedSpecsArgs = {
  limit?: InputMaybe<Scalars['Int']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategySetupRecipesArgs = {
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyTryEditArgs = {
  document?: InputMaybe<Scalars['GenericScalar']['input']>;
  expectedHash?: InputMaybe<Scalars['String']['input']>;
  includeDocument?: InputMaybe<Scalars['Boolean']['input']>;
  irId?: InputMaybe<Scalars['String']['input']>;
  operations: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyValidateArgs = {
  document: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailStrategyValidatePipelineArgs = {
  pipeline: Scalars['GenericScalar']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailTemplateArgs = {
  templateId: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailTemplatesArgs = {
  kind?: InputMaybe<Scalars['String']['input']>;
  status?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailUniverseAfterRulesArgs = {
  asOf?: InputMaybe<Scalars['String']['input']>;
  bucket?: InputMaybe<Scalars['String']['input']>;
  document: Scalars['GenericScalar']['input'];
  endDate: Scalars['String']['input'];
  startDate: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySigmarailUniverseFactsArgs = {
  bucket?: InputMaybe<Scalars['String']['input']>;
  document: Scalars['GenericScalar']['input'];
  endDate: Scalars['String']['input'];
  startDate: Scalars['String']['input'];
  tenantId: Scalars['ID']['input'];
};


export type QuerySsoAuditLogsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  endDate?: InputMaybe<Scalars['String']['input']>;
  eventType?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
  startDate?: InputMaybe<Scalars['String']['input']>;
  success?: InputMaybe<Scalars['Boolean']['input']>;
  tenantId: Scalars['ID']['input'];
  userEmail?: InputMaybe<Scalars['String']['input']>;
};


export type QuerySsoConnectionArgs = {
  id?: InputMaybe<Scalars['ID']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySsoConnectionsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  tenantId: Scalars['ID']['input'];
};


export type QuerySsoDiscoverArgs = {
  email: Scalars['String']['input'];
};


export type QueryTenantArgs = {
  id?: InputMaybe<Scalars['ID']['input']>;
};


export type QueryTenantPasskeysArgs = {
  search?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['ID']['input'];
};

/**
 * Remove a specific role from a member.
 *
 * SECURITY:
 * - Requires 'members.roles.edit' permission
 * - Only owners can remove the Owner role
 * - Cannot remove the last owner's owner role
 * - Non-owners cannot modify owner memberships
 */
export type RemoveRoleFromMemberMutation = {
  __typename?: 'RemoveRoleFromMemberMutation';
  membership?: Maybe<TenantMembershipType>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Rename a passkey. */
export type RenamePasskeyMutation = {
  __typename?: 'RenamePasskeyMutation';
  passkey?: Maybe<PasskeyType>;
};

export type ResendTenantInvitationMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

export type ResendTenantInvitationMutationPayload = {
  __typename?: 'ResendTenantInvitationMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Trigger a backup restoration for a tenant. */
export type RestoreBackupMutation = {
  __typename?: 'RestoreBackupMutation';
  error?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
  /** ID of the created restore record */
  restoreId?: Maybe<Scalars['ID']['output']>;
};

/** Connection class for paginated RestoreRecord lists. */
export type RestoreRecordConnection = {
  __typename?: 'RestoreRecordConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<RestoreRecordEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `RestoreRecord` and its cursor. */
export type RestoreRecordEdge = {
  __typename?: 'RestoreRecordEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<RestoreRecordType>;
};

/** GraphQL type for RestoreRecord. */
export type RestoreRecordType = Node & {
  __typename?: 'RestoreRecordType';
  /** The backup record that was restored */
  backupRecord: BackupRecordType;
  /** When the restoration completed or failed */
  completedAt?: Maybe<Scalars['DateTime']['output']>;
  /** Strategy used for handling conflicting records during restore */
  conflictStrategy: BackupRestoreRecordConflictStrategyChoices;
  createdAt: Scalars['DateTime']['output'];
  /** Error message if restoration failed */
  errorMessage: Scalars['String']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Detailed counts per model: {ModelName: {created: N, updated: N, skipped: N, failed: N}} */
  modelCounts: Scalars['JSONString']['output'];
  /** When the restoration started processing */
  startedAt?: Maybe<Scalars['DateTime']['output']>;
  /** Current status of the restoration */
  status: BackupRestoreRecordStatusChoices;
  /** Total records created across all models */
  totalCreated?: Maybe<Scalars['Int']['output']>;
  /** Total records failed across all models */
  totalFailed?: Maybe<Scalars['Int']['output']>;
  /** Total records skipped across all models */
  totalSkipped?: Maybe<Scalars['Int']['output']>;
  /** Total records updated across all models */
  totalUpdated?: Maybe<Scalars['Int']['output']>;
  updatedAt: Scalars['DateTime']['output'];
};

export type RestoreRecordTypeConnection = {
  __typename?: 'RestoreRecordTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<RestoreRecordTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `RestoreRecordType` and its cursor. */
export type RestoreRecordTypeEdge = {
  __typename?: 'RestoreRecordTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<RestoreRecordType>;
};

/** Revoke all SSO sessions for the current user except the current session. */
export type RevokeAllSessionsMutation = {
  __typename?: 'RevokeAllSessionsMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
  revokedCount?: Maybe<Scalars['Int']['output']>;
};

/** Revoke a SCIM token. Requires tenantId for tenant context. */
export type RevokeScimTokenMutation = {
  __typename?: 'RevokeSCIMTokenMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Revoke an SSO session. */
export type RevokeSessionMutation = {
  __typename?: 'RevokeSessionMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Predefined colors for organization roles. */
export enum RoleColor {
  BLUE = 'BLUE',
  GRAY = 'GRAY',
  GREEN = 'GREEN',
  ORANGE = 'ORANGE',
  PINK = 'PINK',
  PURPLE = 'PURPLE',
  RED = 'RED',
  TEAL = 'TEAL',
  YELLOW = 'YELLOW'
}

export type RollbackTranslationsMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  versionId: Scalars['ID']['input'];
};

/** Rollback to a previous translation version. */
export type RollbackTranslationsMutationPayload = {
  __typename?: 'RollbackTranslationsMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  message?: Maybe<Scalars['String']['output']>;
  success?: Maybe<Scalars['Boolean']['output']>;
};

export type ScimTokenConnection = {
  __typename?: 'SCIMTokenConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<ScimTokenEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `SCIMToken` and its cursor. */
export type ScimTokenEdge = {
  __typename?: 'SCIMTokenEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<ScimTokenType>;
};

/** GraphQL type for SCIM tokens. */
export type ScimTokenType = Node & {
  __typename?: 'SCIMTokenType';
  createdAt: Scalars['DateTime']['output'];
  expiresAt?: Maybe<Scalars['DateTime']['output']>;
  id: Scalars['ID']['output'];
  isActive: Scalars['Boolean']['output'];
  isExpired?: Maybe<Scalars['Boolean']['output']>;
  isValid?: Maybe<Scalars['Boolean']['output']>;
  lastUsedAt?: Maybe<Scalars['DateTime']['output']>;
  lastUsedIp?: Maybe<Scalars['String']['output']>;
  /** Display name for this token */
  name: Scalars['String']['output'];
  requestCount: Scalars['Int']['output'];
  /** First 8 chars of token for identification */
  tokenPrefix: Scalars['String']['output'];
  updatedAt: Scalars['DateTime']['output'];
};

export type SsoAuditLogConnection = {
  __typename?: 'SSOAuditLogConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<SsoAuditLogEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `SSOAuditLog` and its cursor. */
export type SsoAuditLogEdge = {
  __typename?: 'SSOAuditLogEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<SsoAuditLogType>;
};

/** GraphQL type for SSO audit logs. */
export type SsoAuditLogType = Node & {
  __typename?: 'SSOAuditLogType';
  connectionName?: Maybe<Scalars['String']['output']>;
  createdAt: Scalars['DateTime']['output'];
  errorMessage: Scalars['String']['output'];
  eventDescription: Scalars['String']['output'];
  eventType: SsoSsoAuditLogEventTypeChoices;
  id: Scalars['ID']['output'];
  ipAddress?: Maybe<Scalars['String']['output']>;
  metadata: Scalars['JSONString']['output'];
  success: Scalars['Boolean']['output'];
  userEmail?: Maybe<Scalars['String']['output']>;
};

export type SsoConnectionConnection = {
  __typename?: 'SSOConnectionConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<SsoConnectionEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `SSOConnection` and its cursor. */
export type SsoConnectionEdge = {
  __typename?: 'SSOConnectionEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<SsoConnectionType>;
};

/** GraphQL type for SSO connections. */
export type SsoConnectionType = Node & {
  __typename?: 'SSOConnectionType';
  /** List of email domains allowed to use this SSO connection */
  allowedDomains: Scalars['JSONString']['output'];
  connectionType: SsoTenantSsoConnectionConnectionTypeChoices;
  createdAt: Scalars['DateTime']['output'];
  /** When enabled, users from allowed domains must use SSO to access this tenant. Password login will not grant access. */
  enforceSso: Scalars['Boolean']['output'];
  /** Mapping of IdP groups to tenant roles */
  groupRoleMapping: Scalars['JSONString']['output'];
  id: Scalars['ID']['output'];
  isActive?: Maybe<Scalars['Boolean']['output']>;
  isOidc?: Maybe<Scalars['Boolean']['output']>;
  isSaml?: Maybe<Scalars['Boolean']['output']>;
  /** Automatically create users on first SSO login */
  jitProvisioningEnabled: Scalars['Boolean']['output'];
  lastLoginAt?: Maybe<Scalars['DateTime']['output']>;
  loginCount: Scalars['Int']['output'];
  /** Display name for this SSO connection */
  name: Scalars['String']['output'];
  oidcAuthorizationEndpoint: Scalars['String']['output'];
  oidcCallbackUrl?: Maybe<Scalars['String']['output']>;
  /** Mapping of OIDC claims to user fields */
  oidcClaimMapping: Scalars['JSONString']['output'];
  oidcClientId: Scalars['String']['output'];
  oidcIssuer: Scalars['String']['output'];
  oidcJwksUri: Scalars['String']['output'];
  oidcLoginUrl?: Maybe<Scalars['String']['output']>;
  /** Space-separated list of OAuth scopes */
  oidcScopes: Scalars['String']['output'];
  oidcTokenEndpoint: Scalars['String']['output'];
  oidcUserinfoEndpoint: Scalars['String']['output'];
  /** Mapping of SAML attributes to user fields */
  samlAttributeMapping: Scalars['JSONString']['output'];
  samlEntityId: Scalars['String']['output'];
  samlNameIdFormat: SsoTenantSsoConnectionSamlNameIdFormatChoices;
  /** Single Logout URL */
  samlSloUrl: Scalars['String']['output'];
  samlSsoUrl: Scalars['String']['output'];
  samlWantAssertionsSigned: Scalars['Boolean']['output'];
  samlWantResponseSigned: Scalars['Boolean']['output'];
  spAcsUrl?: Maybe<Scalars['String']['output']>;
  spEntityId?: Maybe<Scalars['String']['output']>;
  spMetadataUrl?: Maybe<Scalars['String']['output']>;
  status: SsoTenantSsoConnectionStatusChoices;
  updatedAt: Scalars['DateTime']['output'];
};

export type SsoDiscoveryConnectionType = {
  __typename?: 'SSODiscoveryConnectionType';
  id?: Maybe<Scalars['String']['output']>;
  loginUrl?: Maybe<Scalars['String']['output']>;
  name?: Maybe<Scalars['String']['output']>;
  tenantId?: Maybe<Scalars['String']['output']>;
  tenantName?: Maybe<Scalars['String']['output']>;
  type?: Maybe<Scalars['String']['output']>;
};

export type SsoDiscoveryResultType = {
  __typename?: 'SSODiscoveryResultType';
  connections?: Maybe<Array<Maybe<SsoDiscoveryConnectionType>>>;
  requireSso?: Maybe<Scalars['Boolean']['output']>;
  ssoAvailable?: Maybe<Scalars['Boolean']['output']>;
};

export type SsoSessionConnection = {
  __typename?: 'SSOSessionConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<SsoSessionEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `SSOSession` and its cursor. */
export type SsoSessionEdge = {
  __typename?: 'SSOSessionEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<SsoSessionType>;
};

/** GraphQL type for SSO sessions. */
export type SsoSessionType = Node & {
  __typename?: 'SSOSessionType';
  browser: Scalars['String']['output'];
  createdAt: Scalars['DateTime']['output'];
  deviceName: Scalars['String']['output'];
  deviceType: Scalars['String']['output'];
  expiresAt: Scalars['DateTime']['output'];
  id: Scalars['ID']['output'];
  ipAddress?: Maybe<Scalars['String']['output']>;
  isActive: Scalars['Boolean']['output'];
  isCurrent?: Maybe<Scalars['Boolean']['output']>;
  isExpired?: Maybe<Scalars['Boolean']['output']>;
  isValid?: Maybe<Scalars['Boolean']['output']>;
  lastActivityAt: Scalars['DateTime']['output'];
  location: Scalars['String']['output'];
  operatingSystem: Scalars['String']['output'];
  sessionId: Scalars['String']['output'];
};

/**
 * Mutation to send a message to the AI assistant.
 * The response is streamed via the AiChatSubscription.
 */
export type SendAiMessageMutation = {
  __typename?: 'SendAiMessageMutation';
  error?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

export type SigmaRailAccount = {
  __typename?: 'SigmaRailAccount';
  /** An ID for this account in Studio. It isn't the brokerage's account number. */
  accountId: Scalars['String']['output'];
  /** Cash outside every holding in the newest cash snapshot, in US dollars: the brokerage's cash figure minus the value of the holdings it marks as cash equivalent, which that figure already contains. Negative when the account has borrowed. Null when it isn't known. */
  cashOutsideHoldings?: Maybe<Scalars['Float']['output']>;
  /** Everything in the account's newest holdings snapshot. Empty when it held nothing. */
  holdings: Array<SigmaRailAccountHolding>;
  /** The brokerage's name. Null for a paper account or when it isn't known. */
  institutionName?: Maybe<Scalars['String']['output']>;
  /** The account's name at the brokerage. */
  name: Scalars['String']['output'];
  /** True for a paper account, which holds no real money and belongs in no total. */
  paper: Scalars['Boolean']['output'];
  /** The account's value at each market session, oldest first. The newest is the last close the brokerage has reported, which can be older than snapshotAt. Empty when the account isn't in US dollars. */
  sessions: Array<SigmaRailAccountSession>;
  /** When this account was last read from the brokerage, in UTC: the newer of its holdings snapshot and its cash snapshot, which can differ. A holding's own date is its priceDate. Null if never. */
  snapshotAt?: Maybe<Scalars['String']['output']>;
};

export type SigmaRailAccountHolding = {
  __typename?: 'SigmaRailAccountHolding';
  /** What was paid for it, in US dollars: the shares held times the brokerage's average purchase price. Null when the brokerage doesn't say. */
  cost?: Maybe<Scalars['Float']['output']>;
  /** The date of that price: the session of the close, or the New York date of the holdings snapshot the brokerage's price came with. Null when the holding has no value. */
  priceDate?: Maybe<Scalars['String']['output']>;
  /** Which price valued it. closeunadj: SigmaRail's stored unadjusted close. brokerage: the brokerage's own price, used only when no close is stored. Null when the holding has no value. */
  priceSource?: Maybe<Scalars['String']['output']>;
  /** The symbol's return on priceDate, as a fraction: its adjusted close on priceDate over its adjusted close on the session before, minus 1. Null unless priceSource is closeunadj, and when either close isn't stored. */
  ret1d?: Maybe<Scalars['Float']['output']>;
  /** The holding's symbol. Null when the brokerage gives none. */
  symbol?: Maybe<Scalars['String']['output']>;
  /** Its value in US dollars: the shares in the account's newest holdings snapshot times the price priceSource names; priceDate is that price's date. Negative for a short position. Null for an option, for a holding in another currency and when no price is known. */
  value?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailAccountSession = {
  __typename?: 'SigmaRailAccountSession';
  /** The session's date. */
  date: Scalars['String']['output'];
  /** Deposits minus withdrawals since the session before, in US dollars. Null when the account has an activity whose kind or date isn't known, or a transfer with no cash amount, in that time: the session's return is then unknown. */
  netDeposits?: Maybe<Scalars['Float']['output']>;
  /** SPY's close on the session, adjusted for splits. Null when it isn't stored. */
  spyClose?: Maybe<Scalars['Float']['output']>;
  /** Whether the account's own records support totalEquity: it is within 1% of the latest holdings walked back through the account's activities and priced at this session's close, plus cash. A return over a session that isn't supported is unknown. */
  supported: Scalars['Boolean']['output'];
  /** The account's whole value at the session's close, in US dollars, as the brokerage reports it. */
  totalEquity: Scalars['Float']['output'];
};

export type SigmaRailAccounts = {
  __typename?: 'SigmaRailAccounts';
  /** The stored brokerage accounts that are kept up to date. An empty list means none is stored. Null when refused. */
  accounts?: Maybe<Array<SigmaRailAccount>>;
  /** The latest session with stored prices: the priceDate of every holding valued at a stored close. Null when no price is stored. */
  pricedOn?: Maybe<Scalars['String']['output']>;
  /** Why the accounts aren't given to you. Null when they are. */
  refusal?: Maybe<Scalars['String']['output']>;
  /** When any account was last read from the brokerage, in UTC: the newest snapshotAt. Null if never. */
  snapshotAt?: Maybe<Scalars['String']['output']>;
};

export type SigmaRailStockSnapshot = {
  __typename?: 'SigmaRailStockSnapshot';
  asOfDate?: Maybe<Scalars['String']['output']>;
  atr14Pct?: Maybe<Scalars['Float']['output']>;
  availabilityStatus: Scalars['String']['output'];
  close?: Maybe<Scalars['Float']['output']>;
  companyName?: Maybe<Scalars['String']['output']>;
  industry?: Maybe<Scalars['String']['output']>;
  latestAvailableDate?: Maybe<Scalars['String']['output']>;
  requestedAsOfDate?: Maybe<Scalars['String']['output']>;
  rsRating?: Maybe<Scalars['Float']['output']>;
  sector?: Maybe<Scalars['String']['output']>;
  sma50d?: Maybe<Scalars['Float']['output']>;
  sma200d?: Maybe<Scalars['Float']['output']>;
  stageCode?: Maybe<Scalars['String']['output']>;
  ticker: Scalars['String']['output'];
};

export type SigmaRailStockSummary = {
  __typename?: 'SigmaRailStockSummary';
  /** The session the figures are for. Null when the stock has no session on or before the date asked for. */
  asOfDate?: Maybe<Scalars['String']['output']>;
  /** How asOfDate relates to the date asked for. latest_available: no date was given, so this is the stock's own latest session, which can be long ago if it stopped trading. exact: the date asked for. prior_available: the stock has no session on the date asked for, so this is the latest one before it. no_data: no date was given and no prices are stored for the ticker. no_data_on_or_before_as_of: the stock has no session on or before the date asked for. With the last two, every part except listing is null. */
  availabilityStatus: Scalars['String']['output'];
  /** Daily price bars, oldest first, ending at asOfDate. Prices and volumes are adjusted for splits up to the last data load, and not for dividends. A session without a complete price has no bar, but still counts toward the sessions asked for and the averages. So fewer bars than you asked for doesn't mean the history is complete: read hasEarlierBars. Null when there is no session. */
  bars?: Maybe<Array<SigmaRailStockSummaryBar>>;
  /** Sales and earnings growth, as filed by this session, as fractions: 0.05 means 5%. A filing counts from the session after its filing date. */
  growth?: Maybe<SigmaRailStockSummaryGrowth>;
  /** True when the stock has sessions earlier than the ones asked for in bars. False when it has none, or when the whole history was asked for. Null when there is no session or bars wasn't requested. Use this, not the number of bars, to tell whether the history is complete. */
  hasEarlierBars?: Maybe<Scalars['Boolean']['output']>;
  /** This stock's own latest session, even when it is after the date asked for. Null when no prices are stored for the ticker. */
  latestAvailableDate?: Maybe<Scalars['String']['output']>;
  /** The latest session stored for any stock. When asOfDate is earlier than this, the figures are not current. Null only when no prices are stored at all. */
  latestLoadedDate?: Maybe<Scalars['String']['output']>;
  /** Whether the stock is delisted, and addresses for reading about the company elsewhere. All are today's, whichever session you ask for. */
  listing?: Maybe<SigmaRailStockSummaryListing>;
  /** The company's name, exchange, sector and industry. On a past session, these may not be the ones it had on that date. */
  names?: Maybe<SigmaRailStockSummaryNames>;
  /** How many institutions held the stock, from the latest quarter that counts by this session. A quarter counts from 45 days after it ends. One with fewer than 50 institutions, or fewer than half as many as the quarter before, counts only from 180 days after it ends, so a small company's figures can be about six months old. */
  ownership?: Maybe<SigmaRailStockSummaryOwnership>;
  /** The closing price and what it is measured against. Prices and volumes are adjusted for splits up to the last data load, so on a past session they can differ from the prices traded that day. They are not adjusted for dividends. */
  price?: Maybe<SigmaRailStockSummaryPrice>;
  /** The latest 8 fiscal quarters filed before this session, oldest first, as filed by then. Empty when none had been filed. Null when there is no session. */
  quarters?: Maybe<Array<SigmaRailStockSummaryQuarter>>;
  /** SigmaRail's scores for the stock, from 0 to 100. Higher is better. They are scores, not ranks: 80 does not mean better than 80% of stocks. */
  ratings?: Maybe<SigmaRailStockSummaryRatings>;
  /** The date asked for. Null when no date was given. */
  requestedAsOfDate?: Maybe<Scalars['String']['output']>;
  /** Profitability and liabilities from the company's latest filings, including any later changes to what it first reported. Known only when asOfDate is the same as latestLoadedDate. On any earlier session every figure here is null. */
  restated?: Maybe<SigmaRailStockSummaryRestated>;
  /** The stock's returns and how they rank. Returns are fractions: 0.05 means 5%. They are price change only. Dividends and spin-offs are not included. */
  strength?: Maybe<SigmaRailStockSummaryStrength>;
  /** The ticker this answer is for. */
  ticker: Scalars['String']['output'];
  /** The company's market value and what the price pays for. On a filing date, the ratios can already use that day's filing. The filed quarters and years show it from the next session. */
  valuation?: Maybe<SigmaRailStockSummaryValuation>;
  /** The latest 6 fiscal years filed before this session, oldest first, as filed by then. Empty when none had been filed. Null when there is no session. */
  years?: Maybe<Array<SigmaRailStockSummaryYear>>;
};


export type SigmaRailStockSummaryBarsArgs = {
  sessions?: InputMaybe<Scalars['Int']['input']>;
};

export type SigmaRailStockSummaryBar = {
  __typename?: 'SigmaRailStockSummaryBar';
  /** The closing price, in US dollars, adjusted for splits. */
  close?: Maybe<Scalars['Float']['output']>;
  /** The session's date. */
  date?: Maybe<Scalars['String']['output']>;
  /** The 21-session exponential average of the close, in US dollars. It gives recent sessions more weight. Null before the stock's 21st session. */
  ema21d?: Maybe<Scalars['Float']['output']>;
  /** The highest price of the session, in US dollars, adjusted for splits. */
  high?: Maybe<Scalars['Float']['output']>;
  /** The lowest price of the session, in US dollars, adjusted for splits. */
  low?: Maybe<Scalars['Float']['output']>;
  /** The opening price, in US dollars, adjusted for splits. */
  open?: Maybe<Scalars['Float']['output']>;
  /** The average close of the 50 sessions ending here, in US dollars. Null before the stock's 50th session. */
  sma50d?: Maybe<Scalars['Float']['output']>;
  /** The average close of the 200 sessions ending here, in US dollars. Null before the stock's 200th session. */
  sma200d?: Maybe<Scalars['Float']['output']>;
  /** The closing price of SPY, the S&P 500 ETF, that session, in US dollars, adjusted for splits. Null when SPY has no price that session. */
  spyClose?: Maybe<Scalars['Float']['output']>;
  /** The number of shares traded, adjusted for splits. */
  volume?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryGrowth = {
  __typename?: 'SigmaRailStockSummaryGrowth';
  /** Diluted EPS in the latest filed quarter against the same quarter a year earlier, as a fraction: 0.05 means 5%. When the earlier quarter was a loss, the change is measured against the size of that loss, so a positive figure can still be a loss. Null when the earlier quarter is unknown or was zero. */
  arqEpsGrowthYoy?: Maybe<Scalars['Float']['output']>;
  /** Sales in the latest filed quarter against the same quarter a year earlier, as a fraction: 0.05 means 5%. Null when the earlier quarter is unknown or had no sales. */
  arqRevenueGrowthYoy?: Maybe<Scalars['Float']['output']>;
  /** Diluted EPS in the latest filed fiscal year against the year before, as a fraction: 0.05 means 5%. Null when the year before is unknown, zero or a loss. */
  aryEpsGrowthYoy?: Maybe<Scalars['Float']['output']>;
  /** Sales in the latest filed fiscal year against the year before, as a fraction: 0.05 means 5%. Null when the year before is unknown or had no sales. */
  aryRevenueYoyGrowth?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryListing = {
  __typename?: 'SigmaRailStockSummaryListing';
  /** The address of the company's website. Null when none is stored. */
  companysite?: Maybe<Scalars['String']['output']>;
  /** True when the stock is no longer listed on an exchange. Null when not known. */
  isdelisted?: Maybe<Scalars['Boolean']['output']>;
  /** The address of the company's filings on the SEC's website. Null when none is stored. */
  secfilings?: Maybe<Scalars['String']['output']>;
};

export type SigmaRailStockSummaryNames = {
  __typename?: 'SigmaRailStockSummaryNames';
  /** False means the sector, industry and exchange were not recorded at the time of this session, so they may differ from the ones it had then. True does not prove that they were: many older sessions are marked true by mistake. Don't rely on true for a past session. It says nothing about companyName. */
  classificationPit?: Maybe<Scalars['Boolean']['output']>;
  /** The company's name today, whichever session you ask for. Null when none is stored. */
  companyName?: Maybe<Scalars['String']['output']>;
  /** The exchange the stock is listed on. On a past session it may not be the one it had then. Null when none is stored. */
  exchange?: Maybe<Scalars['String']['output']>;
  /** The company's industry. On a past session it may not be the one it had then. Null when none is stored. */
  industry?: Maybe<Scalars['String']['output']>;
  /** The company's sector. On a past session it may not be the one it had then. Null when none is stored. */
  sector?: Maybe<Scalars['String']['output']>;
};

export type SigmaRailStockSummaryOwnership = {
  __typename?: 'SigmaRailStockSummaryOwnership';
  /** The last day of the quarter these holdings are for. It is not the date they were filed, which is later. Null when no holders are on file. */
  instCalendardate?: Maybe<Scalars['String']['output']>;
  /** The number of institutions holding the stock at the end of the quarter in instCalendardate. Null when no holders are on file. */
  instShrholders?: Maybe<Scalars['Float']['output']>;
  /** The change in the number of institutions from the last earlier quarter that counts, in percent: 5 means 5% more holders. That is usually the quarter before, but can be older. It counts holders, not shares. Null when either quarter is missing. */
  instShrholdersQoqPct?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryPrice = {
  __typename?: 'SigmaRailStockSummaryPrice';
  /** The average of the last 14 sessions' true range, as a percent of the closing price: 2.5 means 2.5%. A session's true range runs from its high to its low and includes any gap from the previous close. Null when the stock has fewer than 15 sessions. */
  atr14Pct?: Maybe<Scalars['Float']['output']>;
  /** The average number of shares traded a day over the last 50 sessions, adjusted for splits. Null when the stock has fewer than 50 sessions. */
  avgVol50d?: Maybe<Scalars['Float']['output']>;
  /** The closing price, in US dollars, adjusted for splits. */
  close?: Maybe<Scalars['Float']['output']>;
  /** The highest price of the last 252 sessions, about 52 weeks, in US dollars. Null when the stock has fewer than 252 sessions. */
  high52w?: Maybe<Scalars['Float']['output']>;
  /** The lowest price of the last 252 sessions, about 52 weeks, in US dollars. Null when the stock has fewer than 252 sessions. */
  low52w?: Maybe<Scalars['Float']['output']>;
  /** The close as a percent of the 52-week high: 100 means at the high, and 90 means 10% below it. Null when the stock has fewer than 252 sessions. */
  priceVs52wHigh?: Maybe<Scalars['Float']['output']>;
  /** The average close of the last 50 sessions, in US dollars. Null when the stock has fewer than 50 sessions. */
  sma50d?: Maybe<Scalars['Float']['output']>;
  /** The average close of the last 200 sessions, in US dollars. Null when the stock has fewer than 200 sessions. */
  sma200d?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryQuarter = {
  __typename?: 'SigmaRailStockSummaryQuarter';
  /** The date this filing was made. Its figures count from the next session. */
  datekey?: Maybe<Scalars['String']['output']>;
  /** Diluted earnings per share for the period, in US dollars. It is the filed figure divided by the filing's exchange rate to the dollar, adjusted for later splits. Null when the diluted figure or the exchange rate is missing. */
  epsdilUsd?: Maybe<Scalars['Float']['output']>;
  /** Gross profit divided by sales for the quarter, as a fraction: 0.4 means 40%. Null when the quarter has no sales. */
  grossmargin?: Maybe<Scalars['Float']['output']>;
  /** Net income divided by sales for the quarter, as a fraction: 0.1 means 10%. Null when the quarter has no sales. */
  netmargin?: Maybe<Scalars['Float']['output']>;
  /** The last day of the fiscal period. */
  reportperiod?: Maybe<Scalars['String']['output']>;
  /** Sales for the period, in US dollars. Null when unknown. A 0 can mean the company didn't report sales. */
  revenueusd?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryRatings = {
  __typename?: 'SigmaRailStockSummaryRatings';
  /** A 0 to 100 score: the average of yearly sales growth and yearly EPS growth over three years, in percent. An average below 0 scores 0, and one above 100 scores 100. Null when either growth rate is unknown, which includes a loss now or three years ago. */
  growthRating?: Maybe<Scalars['Float']['output']>;
  /** A 0 to 100 score that is 60% technical and 40% fundamental. Its technical part is the average of technicalRating and setupQualityRating. Its fundamental part always counts dividends as 0, so the highest score possible is 92. Null when either part is unknown. */
  overallScore?: Maybe<Scalars['Float']['output']>;
  /** A 0 to 100 score for how tight the price is: narrow daily ranges over the last 30 sessions, a 5-session range that is small next to the 90-session range, and volume that is drying up. Being near the 90-day high adds nothing. Up to 10 of the points go only to a stock at least 85% below that high, so any other stock scores 90 at most. A missing input scores no points. With less than 90 sessions of history, the score uses the sessions the stock has. Null when no score is stored for this session. */
  setupQualityRating?: Maybe<Scalars['Float']['output']>;
  /** A 0 to 100 score for the strength of the price trend: relative strength, price against its 50-day and 200-day averages, place in the 52-week range, and volume. With less than a year of history, the averages and the range cover only the sessions the stock has, and a missing relative strength scores no points, so the score can be too high or too low. Null when no score is stored for this session. */
  technicalRating?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryRestated = {
  __typename?: 'SigmaRailStockSummaryRestated';
  /** Liabilities to equity: total liabilities divided by shareholders' equity at the latest quarter end. It is a ratio: 1.5 means $1.50 of liabilities for each $1 of equity. It counts all liabilities, not only borrowings. A negative figure means the company owes more than it owns. Null on any session before latestLoadedDate, or when it is unknown. */
  mrqDe?: Maybe<Scalars['Float']['output']>;
  /** Gross profit divided by sales over the last twelve months, as a fraction: 0.4 means 40%. Null on any session before latestLoadedDate, or when there are no twelve-month sales. */
  mrtGrossmargin?: Maybe<Scalars['Float']['output']>;
  /** Net income divided by sales over the last twelve months, as a fraction: 0.1 means 10%. Null on any session before latestLoadedDate, or when there are no twelve-month sales. */
  mrtNetmargin?: Maybe<Scalars['Float']['output']>;
  /** Return on equity: net income over the last twelve months divided by average shareholders' equity, as a fraction: 0.15 means 15%. Null on any session before latestLoadedDate, or when twelve-month figures or average equity are missing. */
  mrtRoe?: Maybe<Scalars['Float']['output']>;
  /** Return on invested capital: earnings before interest and tax over the last twelve months divided by average invested capital, as a fraction: 0.15 means 15%. Null on any session before latestLoadedDate, or when twelve-month figures or average invested capital are missing. */
  mrtRoic?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryStrength = {
  __typename?: 'SigmaRailStockSummaryStrength';
  /** How the stock's industry group ranks against other groups that session, from 0 to 100, by the average relative strength of its stocks. Higher is stronger, so 1 is weak, not first. The group comes from the stock's SIC code, a US government industry code, so it can differ from the industry field under names. On a past session, this rank may use industries that some stocks didn't have on that date. Null when it can't be ranked. */
  industryGroupRank?: Maybe<Scalars['Float']['output']>;
  /** Price change over the last 21 sessions, about one month, as a fraction: 0.05 means 5%. Null when the stock's history is too short. */
  perf1m?: Maybe<Scalars['Float']['output']>;
  /** Price change over the last 252 sessions, about one year, as a fraction: 0.05 means 5%. Null when the stock's history is too short. */
  perf1y?: Maybe<Scalars['Float']['output']>;
  /** Price change over the last 63 sessions, about three months, as a fraction: 0.05 means 5%. Null when the stock's history is too short. */
  perf3m?: Maybe<Scalars['Float']['output']>;
  /** Price change over the last 5 sessions, as a fraction: 0.05 means 5%. Null when the stock's history is too short. */
  perf5d?: Maybe<Scalars['Float']['output']>;
  /** Price change over the last 126 sessions, about six months, as a fraction: 0.05 means 5%. Null when the stock's history is too short. */
  perf6m?: Maybe<Scalars['Float']['output']>;
  /** Relative strength, from 0 to 100: how the stock's returns over 1, 3, 6 and 12 months rank against all stocks and ETFs that session. Higher is stronger. A stock listed for less than a year is ranked on the periods it has. Null when it can't be ranked. */
  rsRating?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryValuation = {
  __typename?: 'SigmaRailStockSummaryValuation';
  /** Market value, in millions of US dollars: 2500 means $2.5 billion. Null when unknown. */
  marketcap?: Maybe<Scalars['Float']['output']>;
  /** Price to earnings: market value divided by net income. A negative figure means the company made a loss, not that the stock is cheap. Null when unknown. */
  pe?: Maybe<Scalars['Float']['output']>;
  /** Price to sales: market value divided by sales, rounded to one decimal. 0 is a real ratio below 0.05, not a missing one. Null when unknown. */
  ps?: Maybe<Scalars['Float']['output']>;
};

export type SigmaRailStockSummaryYear = {
  __typename?: 'SigmaRailStockSummaryYear';
  /** The date this filing was made. Its figures count from the next session. */
  datekey?: Maybe<Scalars['String']['output']>;
  /** Diluted earnings per share for the period, in US dollars. It is the filed figure divided by the filing's exchange rate to the dollar, adjusted for later splits. Null when the diluted figure or the exchange rate is missing. */
  epsdilUsd?: Maybe<Scalars['Float']['output']>;
  /** The last day of the fiscal period. */
  reportperiod?: Maybe<Scalars['String']['output']>;
  /** Sales for the period, in US dollars. Null when unknown. A 0 can mean the company didn't report sales. */
  revenueusd?: Maybe<Scalars['Float']['output']>;
};

export type SingUpMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  email: Scalars['String']['input'];
  id?: InputMaybe<Scalars['String']['input']>;
  password: Scalars['String']['input'];
};

export type SingUpMutationPayload = {
  __typename?: 'SingUpMutationPayload';
  access?: Maybe<Scalars['String']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  email?: Maybe<Scalars['String']['output']>;
  id?: Maybe<Scalars['String']['output']>;
  refresh?: Maybe<Scalars['String']['output']>;
};

/** An enumeration. */
export enum SsoSsoAuditLogEventTypeChoices {
  /** Device Registered */
  DEVICE_REGISTERED = 'DEVICE_REGISTERED',
  /** Device Removed */
  DEVICE_REMOVED = 'DEVICE_REMOVED',
  /** Group Mapping Applied */
  GROUP_MAPPING_APPLIED = 'GROUP_MAPPING_APPLIED',
  /** IdP Configuration Activated */
  IDP_CONFIG_ACTIVATED = 'IDP_CONFIG_ACTIVATED',
  /** IdP Configuration Created */
  IDP_CONFIG_CREATED = 'IDP_CONFIG_CREATED',
  /** IdP Configuration Deactivated */
  IDP_CONFIG_DEACTIVATED = 'IDP_CONFIG_DEACTIVATED',
  /** IdP Configuration Deleted */
  IDP_CONFIG_DELETED = 'IDP_CONFIG_DELETED',
  /** IdP Configuration Updated */
  IDP_CONFIG_UPDATED = 'IDP_CONFIG_UPDATED',
  /** Passkey Auth Failed */
  PASSKEY_AUTH_FAILED = 'PASSKEY_AUTH_FAILED',
  /** Passkey Auth Success */
  PASSKEY_AUTH_SUCCESS = 'PASSKEY_AUTH_SUCCESS',
  /** Passkey Clone Detected */
  PASSKEY_CLONE_DETECTED = 'PASSKEY_CLONE_DETECTED',
  /** Passkey Registered */
  PASSKEY_REGISTERED = 'PASSKEY_REGISTERED',
  /** Passkey Removed */
  PASSKEY_REMOVED = 'PASSKEY_REMOVED',
  /** SCIM Group Created */
  SCIM_GROUP_CREATED = 'SCIM_GROUP_CREATED',
  /** SCIM Group Deleted */
  SCIM_GROUP_DELETED = 'SCIM_GROUP_DELETED',
  /** SCIM Group Updated */
  SCIM_GROUP_UPDATED = 'SCIM_GROUP_UPDATED',
  /** SCIM User Created */
  SCIM_USER_CREATED = 'SCIM_USER_CREATED',
  /** SCIM User Deleted */
  SCIM_USER_DELETED = 'SCIM_USER_DELETED',
  /** SCIM User Updated */
  SCIM_USER_UPDATED = 'SCIM_USER_UPDATED',
  /** Security Anomaly Detected */
  SECURITY_ANOMALY = 'SECURITY_ANOMALY',
  /** Session Created */
  SESSION_CREATED = 'SESSION_CREATED',
  /** Session Revoked */
  SESSION_REVOKED = 'SESSION_REVOKED',
  /** SSO Enforce Bypass Login */
  SSO_ENFORCE_BYPASS = 'SSO_ENFORCE_BYPASS',
  /** SSO Login Failed */
  SSO_LOGIN_FAILED = 'SSO_LOGIN_FAILED',
  /** SSO Login Initiated */
  SSO_LOGIN_INITIATED = 'SSO_LOGIN_INITIATED',
  /** SSO Login Success */
  SSO_LOGIN_SUCCESS = 'SSO_LOGIN_SUCCESS',
  /** SSO Logout */
  SSO_LOGOUT = 'SSO_LOGOUT',
  /** User Provisioned via JIT */
  USER_PROVISIONED = 'USER_PROVISIONED',
  /** User Updated via SSO */
  USER_UPDATED = 'USER_UPDATED'
}

/** An enumeration. */
export enum SsoTenantSsoConnectionConnectionTypeChoices {
  /** OpenID Connect */
  OIDC = 'OIDC',
  /** SAML 2.0 */
  SAML = 'SAML'
}

/** An enumeration. */
export enum SsoTenantSsoConnectionSamlNameIdFormatChoices {
  /** Email Address */
  URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_EMAILADDRESS = 'URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_EMAILADDRESS',
  /** Unspecified */
  URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_UNSPECIFIED = 'URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_UNSPECIFIED',
  /** Persistent */
  URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_PERSISTENT = 'URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_PERSISTENT',
  /** Transient */
  URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_TRANSIENT = 'URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_TRANSIENT'
}

/** An enumeration. */
export enum SsoTenantSsoConnectionStatusChoices {
  /** Active */
  ACTIVE = 'ACTIVE',
  /** Draft */
  DRAFT = 'DRAFT',
  /** Configuration Error */
  ERROR = 'ERROR',
  /** Inactive */
  INACTIVE = 'INACTIVE'
}

export type StripeChargeType = Node & {
  __typename?: 'StripeChargeType';
  /** Amount charged (as decimal). */
  amount: Scalars['Decimal']['output'];
  /** Amount (as decimal) captured (can be less than the amount attribute on the charge if a partial capture was issued). */
  amountCaptured?: Maybe<Scalars['Decimal']['output']>;
  /** Amount (as decimal) refunded (can be less than the amount attribute on the charge if a partial refund was issued). */
  amountRefunded: Scalars['Decimal']['output'];
  /** ID of the Connect application that created the charge. */
  application: Scalars['String']['output'];
  /** The amount (as decimal) of the application fee (if any) requested for the charge. */
  applicationFeeAmount?: Maybe<Scalars['Decimal']['output']>;
  billingDetails?: Maybe<Scalars['GenericScalar']['output']>;
  /** The full statement descriptor that is passed to card networks, and that is displayed on your customers' credit card and bank statements. Allows you to see what the statement descriptor looks like after the static and dynamic portions are combined. */
  calculatedStatementDescriptor: Scalars['String']['output'];
  /** If the charge was created without capturing, this boolean represents whether or not it is still uncaptured or has since been captured. */
  captured: Scalars['Boolean']['output'];
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** The currency in which the charge was made. */
  currency: Scalars['String']['output'];
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  /** Whether the charge has been disputed. */
  disputed: Scalars['Boolean']['output'];
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** Error code explaining reason for charge failure if available. */
  failureCode?: Maybe<DjstripeChargeFailureCodeChoices>;
  /** Message to user further explaining reason for charge failure if available. */
  failureMessage: Scalars['String']['output'];
  /** Hash with information on fraud assessments for the charge. */
  fraudDetails?: Maybe<Scalars['JSONString']['output']>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** The invoice this charge is for if one exists. */
  invoice?: Maybe<StripeInvoiceType>;
  latestInvoice?: Maybe<StripeInvoiceType>;
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  /** Details about whether or not the payment was accepted, and why. */
  outcome?: Maybe<Scalars['JSONString']['output']>;
  /** True if the charge succeeded, or was successfully authorized for later capture, False otherwise. */
  paid: Scalars['Boolean']['output'];
  /** PaymentIntent associated with this charge, if one exists. */
  paymentIntent?: Maybe<StripePaymentIntentType>;
  /** PaymentMethod used in this charge. */
  paymentMethod?: Maybe<StripePaymentMethodType>;
  /** Details about the payment method at the time of the transaction. */
  paymentMethodDetails?: Maybe<Scalars['JSONString']['output']>;
  pk?: Maybe<Scalars['String']['output']>;
  /** The email address that the receipt for this charge was sent to. */
  receiptEmail: Scalars['String']['output'];
  /** The transaction number that appears on email receipts sent for this charge. */
  receiptNumber: Scalars['String']['output'];
  /** This is the URL to view the receipt for this charge. The receipt is kept up-to-date to the latest state of the charge, including any refunds. If the charge is for an Invoice, the receipt will be stylized as an Invoice receipt. */
  receiptUrl: Scalars['String']['output'];
  /** Whether or not the charge has been fully refunded. If the charge is only partially refunded, this attribute will still be false. */
  refunded: Scalars['Boolean']['output'];
  /** Shipping information for the charge */
  shipping?: Maybe<Scalars['JSONString']['output']>;
  /** For card charges, use statement_descriptor_suffix instead. Otherwise, you can use this value as the complete description of a charge on your customers' statements. Must contain at least one letter, maximum 22 characters. */
  statementDescriptor?: Maybe<Scalars['String']['output']>;
  /** Provides information about the charge that customers see on their statements. Concatenated with the prefix (shortened descriptor) or statement descriptor that's set on the account to form the complete statement descriptor. Maximum 22 characters for the concatenated descriptor. */
  statementDescriptorSuffix?: Maybe<Scalars['String']['output']>;
  /** The status of the payment. */
  status: DjstripeChargeStatusChoices;
  /** An optional dictionary including the account to automatically transfer to as part of a destination charge. */
  transferData?: Maybe<Scalars['JSONString']['output']>;
  /** A string that identifies this transaction as part of a group. */
  transferGroup?: Maybe<Scalars['String']['output']>;
};

export type StripeChargeTypeConnection = {
  __typename?: 'StripeChargeTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<StripeChargeTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `StripeChargeType` and its cursor. */
export type StripeChargeTypeEdge = {
  __typename?: 'StripeChargeTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripeChargeType>;
};

export type StripeInvoiceType = Node & {
  __typename?: 'StripeInvoiceType';
  /** The country of the business associated with this invoice, most often the business creating the invoice. */
  accountCountry: Scalars['String']['output'];
  /** The public name of the business associated with this invoice, most often the business creating the invoice. */
  accountName: Scalars['String']['output'];
  /** Final amount due (as decimal) at this time for this invoice. If the invoice's total is smaller than the minimum charge amount, for example, or if there is account credit that can be applied to the invoice, the amount_due may be 0. If there is a positive starting_balance for the invoice (the customer owes money), the amount_due will also take that into account. The charge that gets generated for the invoice will be for the amount specified in amount_due. */
  amountDue: Scalars['Decimal']['output'];
  /** The amount, (as decimal), that was paid. */
  amountPaid?: Maybe<Scalars['Decimal']['output']>;
  /** The amount remaining, (as decimal), that is due. */
  amountRemaining?: Maybe<Scalars['Decimal']['output']>;
  /** The fee (as decimal) that will be applied to the invoice and transferred to the application owner's Stripe account when the invoice is paid. */
  applicationFeeAmount?: Maybe<Scalars['Decimal']['output']>;
  /** Number of payment attempts made for this invoice, from the perspective of the payment retry schedule. Any payment attempt counts as the first attempt, and subsequently only automatic retries increment the attempt count. In other words, manual payment attempts after the first attempt do not affect the retry schedule. */
  attemptCount: Scalars['Int']['output'];
  /** Whether or not an attempt has been made to pay the invoice. An invoice is not attempted until 1 hour after the ``invoice.created`` webhook, for example, so you might not want to display that invoice as unpaid to your users. */
  attempted: Scalars['Boolean']['output'];
  /** Controls whether Stripe will perform automatic collection of the invoice. When false, the invoice's state will not automatically advance without an explicit action. */
  autoAdvance?: Maybe<Scalars['Boolean']['output']>;
  /** Indicates the reason why the invoice was created. subscription_cycle indicates an invoice created by a subscription advancing into a new period. subscription_create indicates an invoice created due to creating a subscription. subscription_update indicates an invoice created due to updating a subscription. subscription is set for all old invoices to indicate either a change to a subscription or a period advancement. manual is set for all invoices unrelated to a subscription (for example: created via the invoice editor). The upcoming value is reserved for simulated invoices per the upcoming invoice endpoint. subscription_threshold indicates an invoice created due to a billing threshold being reached. */
  billingReason?: Maybe<DjstripeInvoiceBillingReasonChoices>;
  /** The latest charge generated for this invoice, if any. */
  charge?: Maybe<StripeChargeType>;
  /** The invoice this charge is for if one exists. */
  charges: StripeChargeTypeConnection;
  /** When charging automatically, Stripe will attempt to pay this invoice using the default source attached to the customer. When sending an invoice, Stripe will email this invoice to the customer with payment instructions. */
  collectionMethod?: Maybe<DjstripeInvoiceCollectionMethodChoices>;
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** Three-letter ISO currency code */
  currency: Scalars['String']['output'];
  /** The customer's address. Until the invoice is finalized, this field will equal customer.address. Once the invoice is finalized, this field will no longer be updated. */
  customerAddress?: Maybe<Scalars['JSONString']['output']>;
  /** The customer's email. Until the invoice is finalized, this field will equal customer.email. Once the invoice is finalized, this field will no longer be updated. */
  customerEmail: Scalars['String']['output'];
  /** The customer's name. Until the invoice is finalized, this field will equal customer.name. Once the invoice is finalized, this field will no longer be updated. */
  customerName: Scalars['String']['output'];
  /** The customer's phone number. Until the invoice is finalized, this field will equal customer.phone. Once the invoice is finalized, this field will no longer be updated. */
  customerPhone: Scalars['String']['output'];
  /** The customer's shipping information. Until the invoice is finalized, this field will equal customer.shipping. Once the invoice is finalized, this field will no longer be updated. */
  customerShipping?: Maybe<Scalars['JSONString']['output']>;
  /** The customer's tax exempt status. Until the invoice is finalized, this field will equal customer.tax_exempt. Once the invoice is finalized, this field will no longer be updated. */
  customerTaxExempt: DjstripeInvoiceCustomerTaxExemptChoices;
  /** Default payment method for the invoice. It must belong to the customer associated with the invoice. If not set, defaults to the subscription's default payment method, if any, or to the default payment method in the customer's invoice settings. */
  defaultPaymentMethod?: Maybe<StripePaymentMethodType>;
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  /** Deprecated! Please use discounts instead. Describes the current discount applied to this subscription, if there is one. When billing, a discount applied to a subscription overrides a discount applied on a customer-wide basis. */
  discount?: Maybe<Scalars['JSONString']['output']>;
  /** The discounts applied to the invoice. Line item discounts are applied before invoice discounts. */
  discounts?: Maybe<Scalars['JSONString']['output']>;
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** The date on which payment for this invoice is due. This value will be null for invoices where billing=charge_automatically. */
  dueDate?: Maybe<Scalars['DateTime']['output']>;
  /** Ending customer balance (in cents) after attempting to pay invoice. If the invoice has not been attempted yet, this will be null. */
  endingBalance?: Maybe<Scalars['BigInt']['output']>;
  /** Footer displayed on the invoice. */
  footer: Scalars['String']['output'];
  /** The URL for the hosted invoice page, which allows customers to view and pay an invoice. If the invoice has not been frozen yet, this will be null. */
  hostedInvoiceUrl: Scalars['String']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** The link to download the PDF for the invoice. If the invoice has not been frozen yet, this will be null. */
  invoicePdf: Scalars['String']['output'];
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  /** The time at which payment will next be attempted. */
  nextPaymentAttempt?: Maybe<Scalars['DateTime']['output']>;
  /** A unique, identifying string that appears on emails sent to the customer for this invoice. This starts with the customer's unique invoice_prefix if it is specified. */
  number: Scalars['String']['output'];
  /** Whether payment was successfully collected for this invoice. An invoice can be paid (most commonly) with a charge or with credit from the customer's account balance. */
  paid: Scalars['Boolean']['output'];
  /** The PaymentIntent associated with this invoice. The PaymentIntent is generated when the invoice is finalized, and can then be used to pay the invoice.Note that voiding an invoice will cancel the PaymentIntent */
  paymentIntent?: Maybe<StripePaymentIntentType>;
  /** End of the usage period during which invoice items were added to this invoice. */
  periodEnd: Scalars['DateTime']['output'];
  /** Start of the usage period during which invoice items were added to this invoice. */
  periodStart: Scalars['DateTime']['output'];
  pk?: Maybe<Scalars['String']['output']>;
  /** Total amount (in cents) of all post-payment credit notes issued for this invoice. */
  postPaymentCreditNotesAmount?: Maybe<Scalars['BigInt']['output']>;
  /** Total amount (in cents) of all pre-payment credit notes issued for this invoice. */
  prePaymentCreditNotesAmount?: Maybe<Scalars['BigInt']['output']>;
  /** This is the transaction number that appears on email receipts sent for this invoice. */
  receiptNumber?: Maybe<Scalars['String']['output']>;
  /** Starting customer balance (in cents) before attempting to pay invoice. If the invoice has not been attempted yet, this will be the current customer balance. */
  startingBalance: Scalars['BigInt']['output'];
  /** An arbitrary string to be displayed on your customer's credit card statement. The statement description may not include <>"' characters, and will appear on your customer's statement in capital letters. Non-ASCII characters are automatically stripped. While most banks display this information consistently, some may display it incorrectly or not at all. */
  statementDescriptor: Scalars['String']['output'];
  /** The status of the invoice, one of draft, open, paid, uncollectible, or void. */
  status?: Maybe<DjstripeInvoiceStatusChoices>;
  statusTransitions?: Maybe<Scalars['JSONString']['output']>;
  /** The subscription that this invoice was prepared for, if any. */
  subscription?: Maybe<StripeSubscriptionType>;
  /** Only set for upcoming invoices that preview prorations. The time used to calculate prorations. */
  subscriptionProrationDate?: Maybe<Scalars['DateTime']['output']>;
  /** Total (as decimal) of all subscriptions, invoice items, and prorations on the invoice before any discount or tax is applied. */
  subtotal: Scalars['Decimal']['output'];
  /** The amount (as decimal) of tax included in the total, calculated from ``tax_percent`` and the subtotal. If no ``tax_percent`` is defined, this value will be null. */
  tax?: Maybe<Scalars['Decimal']['output']>;
  /** This percentage of the subtotal has been added to the total amount of the invoice, including invoice line items and discounts. This field is inherited from the subscription's ``tax_percent`` field, but can be changed before the invoice is paid. This field defaults to null. */
  taxPercent?: Maybe<Scalars['Decimal']['output']>;
  /** If billing_reason is set to subscription_threshold this returns more information on which threshold rules triggered the invoice. */
  thresholdReason?: Maybe<Scalars['JSONString']['output']>;
  total: Scalars['Decimal']['output'];
  /** The time at which webhooks for this invoice were successfully delivered (if the invoice had no webhooks to deliver, this will match `date`). Invoice payment is delayed until webhooks are delivered, or until all webhook delivery attempts have been exhausted. */
  webhooksDeliveredAt?: Maybe<Scalars['DateTime']['output']>;
};


export type StripeInvoiceTypeChargesArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

export type StripePaymentIntentType = Node & {
  __typename?: 'StripePaymentIntentType';
  /** Amount (in cents) intended to be collected by this PaymentIntent. */
  amount: Scalars['BigInt']['output'];
  /** The client secret of this PaymentIntent. Used for client-side retrieval using a publishable key. */
  clientSecret: Scalars['String']['output'];
  /** Three-letter ISO currency code */
  currency: Scalars['String']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  pk?: Maybe<Scalars['String']['output']>;
};

export type StripePaymentMethodType = Node & {
  __typename?: 'StripePaymentMethodType';
  billingDetails?: Maybe<Scalars['GenericScalar']['output']>;
  card?: Maybe<Scalars['GenericScalar']['output']>;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  pk?: Maybe<Scalars['String']['output']>;
  /** The type of the PaymentMethod. */
  type: DjstripePaymentMethodTypeChoices;
};

export type StripePriceConnection = {
  __typename?: 'StripePriceConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<StripePriceEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `StripePrice` and its cursor. */
export type StripePriceEdge = {
  __typename?: 'StripePriceEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripePriceType>;
};

export type StripePriceType = Node & {
  __typename?: 'StripePriceType';
  /** Whether the price can be used for new purchases. */
  active: Scalars['Boolean']['output'];
  /** Describes how to compute the price per period. Either `per_unit` or `tiered`. `per_unit` indicates that the fixed amount (specified in `unit_amount` or `unit_amount_decimal`) will be charged per unit in `quantity` (for prices with `usage_type=licensed`), or per unit of total usage (for prices with `usage_type=metered`). `tiered` indicates that the unit pricing will be computed using a tiering strategy as defined using the `tiers` and `tiers_mode` attributes. */
  billingScheme?: Maybe<DjstripePriceBillingSchemeChoices>;
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** Three-letter ISO currency code */
  currency: Scalars['String']['output'];
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A lookup key used to retrieve prices dynamically from a static string. */
  lookupKey?: Maybe<Scalars['String']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  /** A brief description of the plan, hidden from customers. */
  nickname: Scalars['String']['output'];
  pk?: Maybe<Scalars['String']['output']>;
  /** The product this price is associated with. */
  product: StripeProductType;
  /** The default price this product is associated with. */
  products: StripeProductTypeConnection;
  /** The recurring components of a price such as `interval` and `usage_type`. */
  recurring?: Maybe<Scalars['JSONString']['output']>;
  /** Each element represents a pricing tier. This parameter requires `billing_scheme` to be set to `tiered`. */
  tiers?: Maybe<Scalars['JSONString']['output']>;
  /** Defines if the tiering price should be `graduated` or `volume` based. In `volume`-based tiering, the maximum quantity within a period determines the per unit price, in `graduated` tiering pricing can successively change as the quantity grows. */
  tiersMode?: Maybe<DjstripePriceTiersModeChoices>;
  /** Apply a transformation to the reported usage or set quantity before computing the amount billed. Cannot be combined with `tiers`. */
  transformQuantity?: Maybe<Scalars['JSONString']['output']>;
  /** Whether the price is for a one-time purchase or a recurring (subscription) purchase. */
  type: DjstripePriceTypeChoices;
  /** The unit amount in cents to be charged, represented as a whole integer if possible. Null if a sub-cent precision is required. */
  unitAmount?: Maybe<Scalars['BigInt']['output']>;
  /** The unit amount in cents to be charged, represented as a decimal string with at most 12 decimal places. */
  unitAmountDecimal?: Maybe<Scalars['Decimal']['output']>;
};


export type StripePriceTypeProductsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

export type StripePriceTypeConnection = {
  __typename?: 'StripePriceTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<StripePriceTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `StripePriceType` and its cursor. */
export type StripePriceTypeEdge = {
  __typename?: 'StripePriceTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripePriceType>;
};

export type StripeProductType = Node & {
  __typename?: 'StripeProductType';
  /** Whether the product is currently available for purchase. Only applicable to products of `type=good`. */
  active?: Maybe<Scalars['Boolean']['output']>;
  /** A list of up to 5 attributes that each SKU can provide values for (e.g., `["color", "size"]`). Only applicable to products of `type=good`. */
  attributes?: Maybe<Scalars['JSONString']['output']>;
  /** A short one-line description of the product, meant to be displayableto the customer. Only applicable to products of `type=good`. */
  caption: Scalars['String']['output'];
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** An array of connect application identifiers that cannot purchase this product. Only applicable to products of `type=good`. */
  deactivateOn?: Maybe<Scalars['JSONString']['output']>;
  /** The default price this product is associated with. */
  defaultPrice?: Maybe<StripePriceType>;
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** A list of up to 8 URLs of images for this product, meant to be displayable to the customer. Only applicable to products of `type=good`. */
  images?: Maybe<Scalars['JSONString']['output']>;
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  /** The product's name, meant to be displayable to the customer. Applicable to both `service` and `good` types. */
  name: Scalars['String']['output'];
  /** The dimensions of this product for shipping purposes. A SKU associated with this product can override this value by having its own `package_dimensions`. Only applicable to products of `type=good`. */
  packageDimensions?: Maybe<Scalars['JSONString']['output']>;
  pk?: Maybe<Scalars['String']['output']>;
  /** The product whose pricing this plan determines. */
  planSet: SubscriptionPlanTypeConnection;
  /** The product this price is associated with. */
  prices: StripePriceTypeConnection;
  /** Whether this product is a shipped good. Only applicable to products of `type=good`. */
  shippable?: Maybe<Scalars['Boolean']['output']>;
  /** Extra information about a product which will appear on your customer's credit card statement. In the case that multiple products are billed at once, the first statement descriptor will be used. Only available on products of type=`service`. */
  statementDescriptor: Scalars['String']['output'];
  /** The type of the product. The product is either of type `good`, which is eligible for use with Orders and SKUs, or `service`, which is eligible for use with Subscriptions and Plans. */
  type: DjstripeProductTypeChoices;
  unitLabel: Scalars['String']['output'];
  /** A URL of a publicly-accessible webpage for this product. Only applicable to products of `type=good`. */
  url?: Maybe<Scalars['String']['output']>;
};


export type StripeProductTypePlanSetArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};


export type StripeProductTypePricesArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

export type StripeProductTypeConnection = {
  __typename?: 'StripeProductTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<StripeProductTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `StripeProductType` and its cursor. */
export type StripeProductTypeEdge = {
  __typename?: 'StripeProductTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripeProductType>;
};

export type StripeSetupIntentType = Node & {
  __typename?: 'StripeSetupIntentType';
  /** ID of the Connect application that created the SetupIntent. */
  application: Scalars['String']['output'];
  /** Reason for cancellation of this SetupIntent, one of abandoned, requested_by_customer, or duplicate */
  cancellationReason?: Maybe<DjstripeSetupIntentCancellationReasonChoices>;
  /** The client secret of this SetupIntent. Used for client-side retrieval using a publishable key. */
  clientSecret: Scalars['String']['output'];
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** The error encountered in the previous SetupIntent confirmation. */
  lastSetupError?: Maybe<Scalars['JSONString']['output']>;
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  /** If present, this property tells you what actions you need to take inorder for your customer to continue payment setup. */
  nextAction?: Maybe<Scalars['JSONString']['output']>;
  /** Payment method used in this PaymentIntent. */
  paymentMethod?: Maybe<StripePaymentMethodType>;
  /** The list of payment method types (e.g. card) that this PaymentIntent is allowed to use. */
  paymentMethodTypes: Scalars['JSONString']['output'];
  pk?: Maybe<Scalars['String']['output']>;
  /** Status of this SetupIntent, one of requires_payment_method, requires_confirmation, requires_action, processing, canceled, or succeeded. */
  status: DjstripeSetupIntentStatusChoices;
  /** Indicates how the payment method is intended to be used in the future. */
  usage: DjstripeSetupIntentUsageChoices;
};

export type StripeSubscriptionType = Node & {
  __typename?: 'StripeSubscriptionType';
  /** End of the current period for which the subscription has been invoiced. At the end of this period, a new invoice will be created. */
  currentPeriodEnd: Scalars['DateTime']['output'];
  /** Start of the current period for which the subscription has been invoiced. */
  currentPeriodStart: Scalars['DateTime']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  pk?: Maybe<Scalars['String']['output']>;
  plan?: Maybe<SubscriptionPlanType>;
  /** Date when the subscription was first created. The date might differ from the created date due to backdating. */
  startDate?: Maybe<Scalars['DateTime']['output']>;
  /** The status of this subscription. */
  status: DjstripeSubscriptionStatusChoices;
  /** If the subscription has a trial, the end of that trial. */
  trialEnd?: Maybe<Scalars['DateTime']['output']>;
  /** If the subscription has a trial, the beginning of that trial. */
  trialStart?: Maybe<Scalars['DateTime']['output']>;
};

export type StripeSubscriptionTypeConnection = {
  __typename?: 'StripeSubscriptionTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<StripeSubscriptionTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `StripeSubscriptionType` and its cursor. */
export type StripeSubscriptionTypeEdge = {
  __typename?: 'StripeSubscriptionTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<StripeSubscriptionType>;
};

export type SubscriptionPlanType = Node & {
  __typename?: 'SubscriptionPlanType';
  /** Whether the plan can be used for new purchases. */
  active: Scalars['Boolean']['output'];
  /** Specifies a usage aggregation strategy for plans of usage_type=metered. Allowed values are `sum` for summing up all usage during a period, `last_during_period` for picking the last usage record reported within a period, `last_ever` for picking the last usage record ever (across period bounds) or max which picks the usage record with the maximum reported usage during a period. Defaults to `sum`. */
  aggregateUsage?: Maybe<DjstripePlanAggregateUsageChoices>;
  /** Amount (as decimal) to be charged on the interval specified. */
  amount?: Maybe<Scalars['Decimal']['output']>;
  /** The unit amount in cents to be charged, represented as a decimal string with at most 12 decimal places. */
  amountDecimal?: Maybe<Scalars['Decimal']['output']>;
  /** Describes how to compute the price per period. Either `per_unit` or `tiered`. `per_unit` indicates that the fixed amount (specified in amount) will be charged per unit in quantity (for plans with `usage_type=licensed`), or per unit of total usage (for plans with `usage_type=metered`). `tiered` indicates that the unit pricing will be computed using a tiering strategy as defined using the tiers and tiers_mode attributes. */
  billingScheme?: Maybe<DjstripePlanBillingSchemeChoices>;
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** Three-letter ISO currency code */
  currency: Scalars['String']['output'];
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** The frequency with which a subscription should be billed. */
  interval: DjstripePlanIntervalChoices;
  /** The number of intervals (specified in the interval property) between each subscription billing. */
  intervalCount?: Maybe<Scalars['Int']['output']>;
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  /** A brief description of the plan, hidden from customers. */
  nickname: Scalars['String']['output'];
  pk?: Maybe<Scalars['String']['output']>;
  /** The product whose pricing this plan determines. */
  product?: Maybe<StripeProductType>;
  /** The plan associated with this subscription. This value will be `null` for multi-plan subscriptions */
  subscriptions: StripeSubscriptionTypeConnection;
  /** Each element represents a pricing tier. This parameter requires `billing_scheme` to be set to `tiered`. */
  tiers?: Maybe<Scalars['JSONString']['output']>;
  /** Defines if the tiering price should be `graduated` or `volume` based. In `volume`-based tiering, the maximum quantity within a period determines the per unit price, in `graduated` tiering pricing can successively change as the quantity grows. */
  tiersMode?: Maybe<DjstripePlanTiersModeChoices>;
  /** Apply a transformation to the reported usage or set quantity before computing the billed price. Cannot be combined with `tiers`. */
  transformUsage?: Maybe<Scalars['JSONString']['output']>;
  /** Number of trial period days granted when subscribing a customer to this plan. Null if the plan has no trial period. */
  trialPeriodDays?: Maybe<Scalars['Int']['output']>;
  /** Configures how the quantity per period should be determined, can be either `metered` or `licensed`. `licensed` will automatically bill the `quantity` set for a plan when adding it to a subscription, `metered` will aggregate the total usage based on usage records. Defaults to `licensed`. */
  usageType: DjstripePlanUsageTypeChoices;
};


export type SubscriptionPlanTypeSubscriptionsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

export type SubscriptionPlanTypeConnection = {
  __typename?: 'SubscriptionPlanTypeConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<SubscriptionPlanTypeEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `SubscriptionPlanType` and its cursor. */
export type SubscriptionPlanTypeEdge = {
  __typename?: 'SubscriptionPlanTypeEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<SubscriptionPlanType>;
};

/** A Relay edge containing a `SubscriptionSchedule` and its cursor. */
export type SubscriptionScheduleEdge = {
  __typename?: 'SubscriptionScheduleEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<SubscriptionScheduleType>;
};

export type SubscriptionSchedulePhaseItemType = {
  __typename?: 'SubscriptionSchedulePhaseItemType';
  price?: Maybe<StripePriceType>;
  quantity?: Maybe<Scalars['Int']['output']>;
};

export type SubscriptionSchedulePhaseType = {
  __typename?: 'SubscriptionSchedulePhaseType';
  endDate?: Maybe<Scalars['String']['output']>;
  item?: Maybe<SubscriptionSchedulePhaseItemType>;
  startDate?: Maybe<Scalars['DateTime']['output']>;
  trialEnd?: Maybe<Scalars['String']['output']>;
};

export type SubscriptionScheduleType = Node & {
  __typename?: 'SubscriptionScheduleType';
  canActivateTrial?: Maybe<Scalars['Boolean']['output']>;
  /** Time at which the subscription schedule was canceled. */
  canceledAt?: Maybe<Scalars['DateTime']['output']>;
  /** Time at which the subscription schedule was completed. */
  completedAt?: Maybe<Scalars['DateTime']['output']>;
  /** The datetime this object was created in stripe. */
  created?: Maybe<Scalars['DateTime']['output']>;
  /** Object representing the start and end dates for the current phase of the subscription schedule, if it is `active`. */
  currentPhase?: Maybe<Scalars['JSONString']['output']>;
  defaultPaymentMethod?: Maybe<StripePaymentMethodType>;
  /** Object representing the subscription schedule's default settings. */
  defaultSettings?: Maybe<Scalars['JSONString']['output']>;
  /** A description of this object. */
  description?: Maybe<Scalars['String']['output']>;
  djstripeCreated: Scalars['DateTime']['output'];
  djstripeId: Scalars['ID']['output'];
  djstripeUpdated: Scalars['DateTime']['output'];
  /** Behavior of the subscription schedule and underlying subscription when it ends. */
  endBehavior: DjstripeSubscriptionScheduleEndBehaviorChoices;
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** Null here indicates that the livemode status is unknown or was previously unrecorded. Otherwise, this field indicates whether this record comes from Stripe test mode or live mode operation. */
  livemode?: Maybe<Scalars['Boolean']['output']>;
  /** A set of key/value pairs that you can attach to an object. It can be useful for storing additional information about an object in a structured format. */
  metadata?: Maybe<Scalars['JSONString']['output']>;
  phases?: Maybe<Array<Maybe<SubscriptionSchedulePhaseType>>>;
  /** Time at which the subscription schedule was released. */
  releasedAt?: Maybe<Scalars['DateTime']['output']>;
  /** The subscription once managed by this subscription schedule (if it is released). */
  releasedSubscription?: Maybe<StripeSubscriptionType>;
  /** The present status of the subscription schedule. Possible values are `not_started`, `active`, `completed`, `released`, and `canceled`. */
  status: DjstripeSubscriptionScheduleStatusChoices;
  subscription?: Maybe<StripeSubscriptionType>;
  /** The schedule associated with this subscription. */
  subscriptions: StripeSubscriptionTypeConnection;
};


export type SubscriptionScheduleTypeSubscriptionsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  offset?: InputMaybe<Scalars['Int']['input']>;
};

export type SyncTranslationKeysMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  translations: Scalars['JSONString']['input'];
};

/** Sync translation keys from master JSON. */
export type SyncTranslationKeysMutationPayload = {
  __typename?: 'SyncTranslationKeysMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  created?: Maybe<Scalars['Int']['output']>;
  deprecated?: Maybe<Scalars['Int']['output']>;
  message?: Maybe<Scalars['String']['output']>;
  success?: Maybe<Scalars['Boolean']['output']>;
  updated?: Maybe<Scalars['Int']['output']>;
};

export type Sys = {
  __typename?: 'Sys';
  environmentId: Scalars['String']['output'];
  firstPublishedAt?: Maybe<Scalars['DateTime']['output']>;
  id: Scalars['String']['output'];
  publishedAt?: Maybe<Scalars['DateTime']['output']>;
  publishedVersion?: Maybe<Scalars['Int']['output']>;
  spaceId: Scalars['String']['output'];
};

export type SysFilter = {
  firstPublishedAt?: InputMaybe<Scalars['DateTime']['input']>;
  firstPublishedAt_exists?: InputMaybe<Scalars['Boolean']['input']>;
  firstPublishedAt_gt?: InputMaybe<Scalars['DateTime']['input']>;
  firstPublishedAt_gte?: InputMaybe<Scalars['DateTime']['input']>;
  firstPublishedAt_in?: InputMaybe<Array<InputMaybe<Scalars['DateTime']['input']>>>;
  firstPublishedAt_lt?: InputMaybe<Scalars['DateTime']['input']>;
  firstPublishedAt_lte?: InputMaybe<Scalars['DateTime']['input']>;
  firstPublishedAt_not?: InputMaybe<Scalars['DateTime']['input']>;
  firstPublishedAt_not_in?: InputMaybe<Array<InputMaybe<Scalars['DateTime']['input']>>>;
  id?: InputMaybe<Scalars['String']['input']>;
  id_contains?: InputMaybe<Scalars['String']['input']>;
  id_exists?: InputMaybe<Scalars['Boolean']['input']>;
  id_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  id_not?: InputMaybe<Scalars['String']['input']>;
  id_not_contains?: InputMaybe<Scalars['String']['input']>;
  id_not_in?: InputMaybe<Array<InputMaybe<Scalars['String']['input']>>>;
  publishedAt?: InputMaybe<Scalars['DateTime']['input']>;
  publishedAt_exists?: InputMaybe<Scalars['Boolean']['input']>;
  publishedAt_gt?: InputMaybe<Scalars['DateTime']['input']>;
  publishedAt_gte?: InputMaybe<Scalars['DateTime']['input']>;
  publishedAt_in?: InputMaybe<Array<InputMaybe<Scalars['DateTime']['input']>>>;
  publishedAt_lt?: InputMaybe<Scalars['DateTime']['input']>;
  publishedAt_lte?: InputMaybe<Scalars['DateTime']['input']>;
  publishedAt_not?: InputMaybe<Scalars['DateTime']['input']>;
  publishedAt_not_in?: InputMaybe<Array<InputMaybe<Scalars['DateTime']['input']>>>;
  publishedVersion?: InputMaybe<Scalars['Float']['input']>;
  publishedVersion_exists?: InputMaybe<Scalars['Boolean']['input']>;
  publishedVersion_gt?: InputMaybe<Scalars['Float']['input']>;
  publishedVersion_gte?: InputMaybe<Scalars['Float']['input']>;
  publishedVersion_in?: InputMaybe<Array<InputMaybe<Scalars['Float']['input']>>>;
  publishedVersion_lt?: InputMaybe<Scalars['Float']['input']>;
  publishedVersion_lte?: InputMaybe<Scalars['Float']['input']>;
  publishedVersion_not?: InputMaybe<Scalars['Float']['input']>;
  publishedVersion_not_in?: InputMaybe<Array<InputMaybe<Scalars['Float']['input']>>>;
};

/** System role types that serve as templates. */
export enum SystemRoleType {
  ADMIN = 'ADMIN',
  MEMBER = 'MEMBER',
  OWNER = 'OWNER'
}

export type TenantConnection = {
  __typename?: 'TenantConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<TenantEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `Tenant` and its cursor. */
export type TenantEdge = {
  __typename?: 'TenantEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<TenantType>;
};

export type TenantMembershipType = Node & {
  __typename?: 'TenantMembershipType';
  avatar?: Maybe<Scalars['String']['output']>;
  effectivePermissions?: Maybe<Array<Maybe<Scalars['String']['output']>>>;
  firstName?: Maybe<Scalars['String']['output']>;
  id: Scalars['ID']['output'];
  invitationAccepted?: Maybe<Scalars['Boolean']['output']>;
  invitationToken?: Maybe<Scalars['String']['output']>;
  inviteeEmailAddress?: Maybe<Scalars['String']['output']>;
  lastName?: Maybe<Scalars['String']['output']>;
  organizationRoles?: Maybe<Array<Maybe<OrganizationRoleType>>>;
  role?: Maybe<TenantUserRole>;
  userEmail?: Maybe<Scalars['String']['output']>;
  userId?: Maybe<Scalars['ID']['output']>;
};

export type TenantPasskeyType = {
  __typename?: 'TenantPasskeyType';
  authenticatorType?: Maybe<Scalars['String']['output']>;
  createdAt?: Maybe<Scalars['DateTime']['output']>;
  deviceType?: Maybe<Scalars['String']['output']>;
  id?: Maybe<Scalars['ID']['output']>;
  isActive?: Maybe<Scalars['Boolean']['output']>;
  lastUsedAt?: Maybe<Scalars['DateTime']['output']>;
  name?: Maybe<Scalars['String']['output']>;
  transports?: Maybe<Scalars['GenericScalar']['output']>;
  useCount?: Maybe<Scalars['Int']['output']>;
  userEmail?: Maybe<Scalars['String']['output']>;
  userName?: Maybe<Scalars['String']['output']>;
};

export type TenantType = Node & {
  __typename?: 'TenantType';
  actionLoggingEnabled?: Maybe<Scalars['Boolean']['output']>;
  billingEmail?: Maybe<Scalars['String']['output']>;
  id: Scalars['ID']['output'];
  membership: TenantMembershipType;
  name?: Maybe<Scalars['String']['output']>;
  slug?: Maybe<Scalars['String']['output']>;
  type?: Maybe<Scalars['String']['output']>;
  userMemberships?: Maybe<Array<Maybe<TenantMembershipType>>>;
};

/**
 * Predefined tenant user roles:
 * - OWNER
 * - ADMIN
 * - MEMBER
 */
export enum TenantUserRole {
  ADMIN = 'ADMIN',
  MEMBER = 'MEMBER',
  OWNER = 'OWNER'
}

export type TestSsoConnectionCheckType = {
  __typename?: 'TestSSOConnectionCheckType';
  details?: Maybe<Scalars['GenericScalar']['output']>;
  message?: Maybe<Scalars['String']['output']>;
  name?: Maybe<Scalars['String']['output']>;
  status?: Maybe<Scalars['String']['output']>;
};

/** Test an SSO connection configuration. Requires tenantId for tenant context. */
export type TestSsoConnectionMutation = {
  __typename?: 'TestSSOConnectionMutation';
  result?: Maybe<TestSsoConnectionPayload>;
};

export type TestSsoConnectionPayload = {
  __typename?: 'TestSSOConnectionPayload';
  checks?: Maybe<Array<Maybe<TestSsoConnectionCheckType>>>;
  connectionId?: Maybe<Scalars['String']['output']>;
  connectionName?: Maybe<Scalars['String']['output']>;
  connectionType?: Maybe<Scalars['String']['output']>;
  overallStatus?: Maybe<Scalars['String']['output']>;
  testedAt?: Maybe<Scalars['String']['output']>;
};

/** Type for translation sync status. */
export type TranslationSyncStatusType = {
  __typename?: 'TranslationSyncStatusType';
  activeKeys?: Maybe<Scalars['Int']['output']>;
  deprecatedKeys?: Maybe<Scalars['Int']['output']>;
  totalKeys?: Maybe<Scalars['Int']['output']>;
};

/** Manually trigger a backup for a tenant. */
export type TriggerBackupMutation = {
  __typename?: 'TriggerBackupMutation';
  backupId?: Maybe<Scalars['ID']['output']>;
  error?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Mark a device as trusted. */
export type TrustDeviceMutation = {
  __typename?: 'TrustDeviceMutation';
  device?: Maybe<UserDeviceType>;
};

/** Remove trust from a device. */
export type UntrustDeviceMutation = {
  __typename?: 'UntrustDeviceMutation';
  device?: Maybe<UserDeviceType>;
};

/** Create or update backup configuration for a tenant. */
export type UpdateBackupConfigMutation = {
  __typename?: 'UpdateBackupConfigMutation';
  backupConfig?: Maybe<BackupConfigType>;
  error?: Maybe<Scalars['String']['output']>;
  ok?: Maybe<Scalars['Boolean']['output']>;
};

/** Change what one app may do, disconnect it, or allow it again. */
export type UpdateConnectedAppMutation = {
  __typename?: 'UpdateConnectedAppMutation';
  connectedApp?: Maybe<ConnectedAppType>;
};

export type UpdateCrudDemoItemMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['ID']['input'];
  name: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

export type UpdateCrudDemoItemMutationPayload = {
  __typename?: 'UpdateCrudDemoItemMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  crudDemoItem?: Maybe<CrudDemoItemType>;
  crudDemoItemEdge?: Maybe<CrudDemoItemEdge>;
};

export type UpdateCurrentUserMutationInput = {
  appearance?: InputMaybe<Scalars['String']['input']>;
  avatar?: InputMaybe<Scalars['Upload']['input']>;
  benchmarkPreferences?: InputMaybe<Scalars['JSONString']['input']>;
  chartPreferences?: InputMaybe<Scalars['JSONString']['input']>;
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  firstName?: InputMaybe<Scalars['String']['input']>;
  language?: InputMaybe<Scalars['String']['input']>;
  lastName?: InputMaybe<Scalars['String']['input']>;
  tablePreferences?: InputMaybe<Scalars['JSONString']['input']>;
  themePreset?: InputMaybe<Scalars['String']['input']>;
  watchlistPreferences?: InputMaybe<Scalars['JSONString']['input']>;
};

export type UpdateCurrentUserMutationPayload = {
  __typename?: 'UpdateCurrentUserMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  userProfile?: Maybe<UserProfileType>;
  userProfileEdge?: Maybe<CurrentUserEdge>;
};

export type UpdateDefaultPaymentMethodMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  tenantId: Scalars['String']['input'];
};

export type UpdateDefaultPaymentMethodMutationPayload = {
  __typename?: 'UpdateDefaultPaymentMethodMutationPayload';
  activeSubscription?: Maybe<SubscriptionScheduleType>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  paymentMethodEdge?: Maybe<PaymentMethodEdge>;
};

export type UpdateNotificationMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['ID']['input'];
  isRead?: InputMaybe<Scalars['Boolean']['input']>;
};

export type UpdateNotificationMutationPayload = {
  __typename?: 'UpdateNotificationMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  hasUnreadNotifications?: Maybe<Scalars['Boolean']['output']>;
  notification?: Maybe<NotificationType>;
  notificationEdge?: Maybe<NotificationEdge>;
  unreadNotificationsCount?: Maybe<Scalars['Int']['output']>;
};

/**
 * Update an existing organization role.
 *
 * SECURITY:
 * - Requires 'org.roles.manage' permission
 * - Cannot modify the Owner role
 * - Users can only add permissions they themselves have (except owners)
 */
export type UpdateOrganizationRoleMutation = {
  __typename?: 'UpdateOrganizationRoleMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
  role?: Maybe<OrganizationRoleType>;
};

export type UpdatePaymentIntentMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['ID']['input'];
  product: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
};

export type UpdatePaymentIntentMutationPayload = {
  __typename?: 'UpdatePaymentIntentMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  paymentIntent?: Maybe<StripePaymentIntentType>;
};

export type UpdateSsoConnectionMutationInput = {
  /** List of email domains allowed to use this SSO connection */
  allowedDomains?: InputMaybe<Scalars['JSONString']['input']>;
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  connectionType?: InputMaybe<Connection_Type>;
  /** When enabled, users from allowed domains must use SSO to access this tenant. Password login will not grant access. */
  enforceSso?: InputMaybe<Scalars['Boolean']['input']>;
  /** Mapping of IdP groups to tenant roles */
  groupRoleMapping?: InputMaybe<Scalars['JSONString']['input']>;
  id?: InputMaybe<Scalars['String']['input']>;
  /** Automatically create users on first SSO login */
  jitProvisioningEnabled?: InputMaybe<Scalars['Boolean']['input']>;
  /** Display name for this SSO connection */
  name?: InputMaybe<Scalars['String']['input']>;
  oidcAuthorizationEndpoint?: InputMaybe<Scalars['String']['input']>;
  /** Mapping of OIDC claims to user fields */
  oidcClaimMapping?: InputMaybe<Scalars['JSONString']['input']>;
  oidcClientId?: InputMaybe<Scalars['String']['input']>;
  /** OIDC client secret. Leave blank to keep existing. Only set when updating. */
  oidcClientSecret?: InputMaybe<Scalars['String']['input']>;
  oidcIssuer?: InputMaybe<Scalars['String']['input']>;
  oidcJwksUri?: InputMaybe<Scalars['String']['input']>;
  /** Space-separated list of OAuth scopes */
  oidcScopes?: InputMaybe<Scalars['String']['input']>;
  oidcTokenEndpoint?: InputMaybe<Scalars['String']['input']>;
  oidcUserinfoEndpoint?: InputMaybe<Scalars['String']['input']>;
  /** Mapping of SAML attributes to user fields */
  samlAttributeMapping?: InputMaybe<Scalars['JSONString']['input']>;
  /** IdP X.509 certificate (PEM format) - for local development */
  samlCertificate?: InputMaybe<Scalars['String']['input']>;
  samlEntityId?: InputMaybe<Scalars['String']['input']>;
  samlNameIdFormat?: InputMaybe<Saml_Name_Id_Format>;
  /** Single Logout URL */
  samlSloUrl?: InputMaybe<Scalars['String']['input']>;
  samlSsoUrl?: InputMaybe<Scalars['String']['input']>;
  samlWantAssertionsSigned?: InputMaybe<Scalars['Boolean']['input']>;
  samlWantResponseSigned?: InputMaybe<Scalars['Boolean']['input']>;
  status?: InputMaybe<Status>;
  tenantId?: InputMaybe<Scalars['String']['input']>;
};

/** Update an existing SSO connection. */
export type UpdateSsoConnectionMutationPayload = {
  __typename?: 'UpdateSSOConnectionMutationPayload';
  /** List of email domains allowed to use this SSO connection */
  allowedDomains?: Maybe<Scalars['JSONString']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  connectionType?: Maybe<Connection_Type>;
  createdAt?: Maybe<Scalars['DateTime']['output']>;
  /** When enabled, users from allowed domains must use SSO to access this tenant. Password login will not grant access. */
  enforceSso?: Maybe<Scalars['Boolean']['output']>;
  /** Mapping of IdP groups to tenant roles */
  groupRoleMapping?: Maybe<Scalars['JSONString']['output']>;
  id?: Maybe<Scalars['String']['output']>;
  /** Automatically create users on first SSO login */
  jitProvisioningEnabled?: Maybe<Scalars['Boolean']['output']>;
  lastLoginAt?: Maybe<Scalars['DateTime']['output']>;
  loginCount?: Maybe<Scalars['Int']['output']>;
  metadataLastUpdated?: Maybe<Scalars['DateTime']['output']>;
  /** Display name for this SSO connection */
  name?: Maybe<Scalars['String']['output']>;
  oidcAuthorizationEndpoint?: Maybe<Scalars['String']['output']>;
  /** Mapping of OIDC claims to user fields */
  oidcClaimMapping?: Maybe<Scalars['JSONString']['output']>;
  oidcClientId?: Maybe<Scalars['String']['output']>;
  oidcIssuer?: Maybe<Scalars['String']['output']>;
  oidcJwksUri?: Maybe<Scalars['String']['output']>;
  /** Space-separated list of OAuth scopes */
  oidcScopes?: Maybe<Scalars['String']['output']>;
  oidcTokenEndpoint?: Maybe<Scalars['String']['output']>;
  oidcUserinfoEndpoint?: Maybe<Scalars['String']['output']>;
  /** Mapping of SAML attributes to user fields */
  samlAttributeMapping?: Maybe<Scalars['JSONString']['output']>;
  /** IdP X.509 certificate (PEM format) - for local development */
  samlCertificate?: Maybe<Scalars['String']['output']>;
  samlEntityId?: Maybe<Scalars['String']['output']>;
  samlNameIdFormat?: Maybe<Saml_Name_Id_Format>;
  /** Single Logout URL */
  samlSloUrl?: Maybe<Scalars['String']['output']>;
  samlSsoUrl?: Maybe<Scalars['String']['output']>;
  samlWantAssertionsSigned?: Maybe<Scalars['Boolean']['output']>;
  samlWantResponseSigned?: Maybe<Scalars['Boolean']['output']>;
  spMetadataXml?: Maybe<Scalars['String']['output']>;
  ssoConnection?: Maybe<SsoConnectionType>;
  status?: Maybe<Status>;
  updatedAt?: Maybe<Scalars['DateTime']['output']>;
};

/** Mutation to enable or disable action logging for a tenant. */
export type UpdateTenantActionLoggingMutation = {
  __typename?: 'UpdateTenantActionLoggingMutation';
  ok?: Maybe<Scalars['Boolean']['output']>;
  tenant?: Maybe<TenantType>;
};

export type UpdateTenantMembershipMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['ID']['input'];
  role: TenantUserRole;
  tenantId: Scalars['String']['input'];
};

export type UpdateTenantMembershipMutationPayload = {
  __typename?: 'UpdateTenantMembershipMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  tenantMembership?: Maybe<TenantMembershipType>;
  tenantMembershipEdge?: Maybe<TenantEdge>;
};

export type UpdateTenantMutationInput = {
  billingEmail?: InputMaybe<Scalars['String']['input']>;
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  id: Scalars['ID']['input'];
  name: Scalars['String']['input'];
};

export type UpdateTenantMutationPayload = {
  __typename?: 'UpdateTenantMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  tenant?: Maybe<TenantType>;
  tenantEdge?: Maybe<TenantEdge>;
};

export type UserDeviceConnection = {
  __typename?: 'UserDeviceConnection';
  /** Contains the nodes in this connection. */
  edges: Array<Maybe<UserDeviceEdge>>;
  /** Pagination data for this connection. */
  pageInfo: PageInfo;
};

/** A Relay edge containing a `UserDevice` and its cursor. */
export type UserDeviceEdge = {
  __typename?: 'UserDeviceEdge';
  /** A cursor for use in pagination */
  cursor: Scalars['String']['output'];
  /** The item at the end of the edge */
  node?: Maybe<UserDeviceType>;
};

/** GraphQL type for user devices. */
export type UserDeviceType = Node & {
  __typename?: 'UserDeviceType';
  browser: Scalars['String']['output'];
  createdAt: Scalars['DateTime']['output'];
  deviceName: Scalars['String']['output'];
  deviceType: Scalars['String']['output'];
  id: Scalars['ID']['output'];
  isBlocked: Scalars['Boolean']['output'];
  isTrusted: Scalars['Boolean']['output'];
  lastIpAddress?: Maybe<Scalars['String']['output']>;
  lastLocation: Scalars['String']['output'];
  lastSeenAt: Scalars['DateTime']['output'];
  operatingSystem: Scalars['String']['output'];
  trustedAt?: Maybe<Scalars['DateTime']['output']>;
};

export type UserProfileType = Node & {
  __typename?: 'UserProfileType';
  appearance?: Maybe<Scalars['String']['output']>;
  avatar?: Maybe<Scalars['String']['output']>;
  /** User's saved custom benchmark symbols for backtest comparisons */
  benchmarkPreferences?: Maybe<Scalars['JSONString']['output']>;
  /** User's SigmaRail chart display preferences */
  chartPreferences: Scalars['JSONString']['output'];
  email?: Maybe<Scalars['String']['output']>;
  firstName: Scalars['String']['output'];
  /** The ID of the object */
  id: Scalars['ID']['output'];
  /** User's preferred language for emails and notifications */
  language: UsersUserProfileLanguageChoices;
  lastName: Scalars['String']['output'];
  /** User's saved SigmaRail table display preferences */
  tablePreferences?: Maybe<Scalars['JSONString']['output']>;
  themePreset?: Maybe<Scalars['String']['output']>;
  user: CurrentUserType;
  /** The hashid of the associated user */
  userId?: Maybe<Scalars['String']['output']>;
  /** User's saved SigmaRail watchlists */
  watchlistPreferences?: Maybe<Scalars['JSONString']['output']>;
};

export type UserType = {
  __typename?: 'UserType';
  avatar?: Maybe<Scalars['String']['output']>;
  email: Scalars['String']['output'];
  firstName?: Maybe<Scalars['String']['output']>;
  id: Scalars['ID']['output'];
  lastName?: Maybe<Scalars['String']['output']>;
};

/** An enumeration. */
export enum UsersUserProfileLanguageChoices {
  /** German */
  DE = 'DE',
  /** English */
  EN = 'EN',
  /** Spanish */
  ES = 'ES',
  /** French */
  FR = 'FR',
  /** Polish */
  PL = 'PL'
}

export type ValidateOtpMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  otpAuthToken?: InputMaybe<Scalars['String']['input']>;
  otpToken: Scalars['String']['input'];
};

export type ValidateOtpMutationPayload = {
  __typename?: 'ValidateOTPMutationPayload';
  access?: Maybe<Scalars['String']['output']>;
  clientMutationId?: Maybe<Scalars['String']['output']>;
  refresh?: Maybe<Scalars['String']['output']>;
};

export type VerifyOtpMutationInput = {
  clientMutationId?: InputMaybe<Scalars['String']['input']>;
  otpToken: Scalars['String']['input'];
};

export type VerifyOtpMutationPayload = {
  __typename?: 'VerifyOTPMutationPayload';
  clientMutationId?: Maybe<Scalars['String']['output']>;
  otpVerified?: Maybe<Scalars['Boolean']['output']>;
};

export type _Node = {
  _id: Scalars['ID']['output'];
};

/** An enumeration. */
export enum Connection_Type {
  /** OpenID Connect */
  OIDC = 'OIDC',
  /** SAML 2.0 */
  SAML = 'SAML'
}

/** An enumeration. */
export enum Saml_Name_Id_Format {
  /** Email Address */
  URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_EMAILADDRESS = 'URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_EMAILADDRESS',
  /** Unspecified */
  URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_UNSPECIFIED = 'URN_OASIS_NAMES_TC_SAML_1_1_NAMEID_FORMAT_UNSPECIFIED',
  /** Persistent */
  URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_PERSISTENT = 'URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_PERSISTENT',
  /** Transient */
  URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_TRANSIENT = 'URN_OASIS_NAMES_TC_SAML_2_0_NAMEID_FORMAT_TRANSIENT'
}

/** An enumeration. */
export enum Status {
  /** Active */
  ACTIVE = 'ACTIVE',
  /** Draft */
  DRAFT = 'DRAFT',
  /** Configuration Error */
  ERROR = 'ERROR',
  /** Inactive */
  INACTIVE = 'INACTIVE'
}

export type AiChatSubscriptionSubscriptionVariables = Exact<{
  conversationId: Scalars['String']['input'];
}>;


export type AiChatSubscriptionSubscription = { __typename?: 'ApiSubscription', aiChat?: { __typename?: 'AiChatSubscription', event?: { __typename?: 'AiChatEventType', eventType: string, message?: string | null, toolName?: string | null, toolDisplayName?: string | null, success?: boolean | null, hasData?: boolean | null, text?: string | null, toolsUsed?: Array<string | null> | null, conversationId?: string | null } | null } | null };

export type SendAiMessageOpMutationVariables = Exact<{
  message: Scalars['String']['input'];
  tenantId: Scalars['String']['input'];
  conversationId: Scalars['String']['input'];
  history?: InputMaybe<Array<InputMaybe<Scalars['JSONString']['input']>> | InputMaybe<Scalars['JSONString']['input']>>;
}>;


export type SendAiMessageOpMutation = { __typename?: 'ApiMutation', sendAiMessage?: { __typename?: 'SendAiMessageMutation', ok?: boolean | null, error?: string | null } | null };

export type PageCursorsFragmentFragment = { __typename?: 'PageCursors', around?: Array<{ __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null> | null, first?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null, last?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null, next?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null, previous?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null } & { ' $fragmentName'?: 'PageCursorsFragmentFragment' };

export type PagedPaginationListTestQueryQueryVariables = Exact<{
  first?: InputMaybe<Scalars['Int']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
}>;


export type PagedPaginationListTestQueryQuery = { __typename?: 'Query', allCrudDemoItems?: { __typename?: 'CrudDemoItemConnection', edges: Array<{ __typename?: 'CrudDemoItemEdge', node?: { __typename?: 'CrudDemoItemType', id: string } | null } | null>, pageCursors?: { __typename?: 'PageCursors', around?: Array<{ __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null> | null, first?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null, last?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null, next?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null, previous?: { __typename?: 'PageCursor', cursor?: string | null, isCurrent?: boolean | null, page?: number | null } | null } | null } | null };

export type PaginationListTestQueryQueryVariables = Exact<{
  first?: InputMaybe<Scalars['Int']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
}>;


export type PaginationListTestQueryQuery = { __typename?: 'Query', allNotifications?: { __typename?: 'NotificationConnection', edges: Array<{ __typename?: 'NotificationEdge', node?: { __typename?: 'NotificationType', id: string } | null } | null>, pageInfo: { __typename?: 'PageInfo', startCursor?: string | null, endCursor?: string | null, hasPreviousPage: boolean, hasNextPage: boolean } } | null };

export type CommonQueryCurrentUserFragmentFragment = { __typename?: 'CurrentUserType', id: string, email: string, firstName?: string | null, lastName?: string | null, language?: string | null, appearance?: string | null, themePreset?: string | null, roles?: Array<string | null> | null, avatar?: string | null, otpVerified: boolean, otpEnabled: boolean } & { ' $fragmentName'?: 'CommonQueryCurrentUserFragmentFragment' };

export type CommonQueryTenantItemFragmentFragment = { __typename?: 'TenantType', id: string, name?: string | null, type?: string | null, actionLoggingEnabled?: boolean | null, membership: (
    { __typename?: 'TenantMembershipType' }
    & { ' $fragmentRefs'?: { 'CommonQueryMembershipFragmentFragment': CommonQueryMembershipFragmentFragment } }
  ) } & { ' $fragmentName'?: 'CommonQueryTenantItemFragmentFragment' };

export type CommonQueryMembershipFragmentFragment = { __typename?: 'TenantMembershipType', id: string, role?: TenantUserRole | null, invitationAccepted?: boolean | null, inviteeEmailAddress?: string | null, invitationToken?: string | null, userId?: string | null, firstName?: string | null, lastName?: string | null, userEmail?: string | null, avatar?: string | null } & { ' $fragmentName'?: 'CommonQueryMembershipFragmentFragment' };

export type CommonQueryCurrentUserQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type CommonQueryCurrentUserQueryQuery = { __typename?: 'Query', currentUser?: (
    { __typename?: 'CurrentUserType', tenants?: Array<(
      { __typename?: 'TenantType' }
      & { ' $fragmentRefs'?: { 'CommonQueryTenantItemFragmentFragment': CommonQueryTenantItemFragmentFragment } }
    ) | null> | null }
    & { ' $fragmentRefs'?: { 'CommonQueryCurrentUserFragmentFragment': CommonQueryCurrentUserFragmentFragment } }
  ) | null };

export type BackupConfigQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type BackupConfigQueryQuery = { __typename?: 'Query', backupConfig?: { __typename?: 'BackupConfigType', id: string, enabled: boolean, backupIntervalHours: number, retentionDays: number, emailRecipients?: Array<string | null> | null, selectedModules?: Array<string | null> | null, selectedModels?: Array<string | null> | null, excludedModels?: Array<string | null> | null } | null };

export type AvailableBackupModulesQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type AvailableBackupModulesQueryQuery = { __typename?: 'Query', availableBackupModules?: Array<{ __typename?: 'BackupModuleType', id?: string | null, name?: string | null, description?: string | null, modelCount?: number | null } | null> | null };

export type AvailableBackupModelsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  moduleId: Scalars['String']['input'];
}>;


export type AvailableBackupModelsQueryQuery = { __typename?: 'Query', availableBackupModels?: Array<{ __typename?: 'BackupModelType', appLabel?: string | null, modelName?: string | null, displayName?: string | null, fullName?: string | null } | null> | null };

export type BackupRecordsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  first?: InputMaybe<Scalars['Int']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
}>;


export type BackupRecordsQueryQuery = { __typename?: 'Query', backupRecords?: { __typename?: 'BackupRecordConnection', edges: Array<{ __typename?: 'BackupRecordEdge', node?: { __typename?: 'BackupRecordType', id: string, filePath: string, fileSize?: any | null, status: BackupBackupRecordStatusChoices, errorMessage: string, modelCounts: any, createdAt: any, downloadUrl?: string | null, isEncrypted?: boolean | null } | null } | null>, pageInfo: { __typename?: 'PageInfo', hasNextPage: boolean, endCursor?: string | null } } | null };

export type UpdateBackupConfigMutationMutationVariables = Exact<{
  input: BackupConfigInput;
}>;


export type UpdateBackupConfigMutationMutation = { __typename?: 'ApiMutation', updateBackupConfig?: { __typename?: 'UpdateBackupConfigMutation', ok?: boolean | null, error?: string | null, backupConfig?: { __typename?: 'BackupConfigType', id: string, enabled: boolean, backupIntervalHours: number, retentionDays: number, emailRecipients?: Array<string | null> | null, selectedModules?: Array<string | null> | null, selectedModels?: Array<string | null> | null, excludedModels?: Array<string | null> | null } | null } | null };

export type DeleteBackupMutationMutationVariables = Exact<{
  backupId: Scalars['ID']['input'];
}>;


export type DeleteBackupMutationMutation = { __typename?: 'ApiMutation', deleteBackup?: { __typename?: 'DeleteBackupMutation', ok?: boolean | null, error?: string | null } | null };

export type TriggerBackupMutationMutationVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type TriggerBackupMutationMutation = { __typename?: 'ApiMutation', triggerBackup?: { __typename?: 'TriggerBackupMutation', ok?: boolean | null, error?: string | null, backupId?: string | null } | null };

export type DownloadBackupDecryptedMutationMutationVariables = Exact<{
  backupId: Scalars['ID']['input'];
}>;


export type DownloadBackupDecryptedMutationMutation = { __typename?: 'ApiMutation', downloadBackupDecrypted?: { __typename?: 'DownloadBackupDecryptedMutation', ok?: boolean | null, content?: string | null, error?: string | null } | null };

export type RestoreBackupMutationMutationVariables = Exact<{
  backupId: Scalars['ID']['input'];
  conflictStrategy: ConflictStrategyEnum;
}>;


export type RestoreBackupMutationMutation = { __typename?: 'ApiMutation', restoreBackup?: { __typename?: 'RestoreBackupMutation', ok?: boolean | null, error?: string | null, restoreId?: string | null } | null };

export type BackupEligibleRecipientsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type BackupEligibleRecipientsQueryQuery = { __typename?: 'Query', backupEligibleRecipients?: Array<{ __typename?: 'TenantMembershipType', id: string, userId?: string | null, firstName?: string | null, lastName?: string | null, userEmail?: string | null, invitationAccepted?: boolean | null } | null> | null };

export type RestoreRecordsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  first?: InputMaybe<Scalars['Int']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
}>;


export type RestoreRecordsQueryQuery = { __typename?: 'Query', restoreRecords?: { __typename?: 'RestoreRecordConnection', edges: Array<{ __typename?: 'RestoreRecordEdge', node?: { __typename?: 'RestoreRecordType', id: string, status: BackupRestoreRecordStatusChoices, conflictStrategy: BackupRestoreRecordConflictStrategyChoices, modelCounts: any, errorMessage: string, startedAt?: any | null, completedAt?: any | null, createdAt: any, totalCreated?: number | null, totalUpdated?: number | null, totalSkipped?: number | null, totalFailed?: number | null, backupRecord: { __typename?: 'BackupRecordType', id: string, createdAt: any } } | null } | null>, pageInfo: { __typename?: 'PageInfo', hasNextPage: boolean, endCursor?: string | null } } | null };

export type ConfigContentfulAppConfigQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type ConfigContentfulAppConfigQueryQuery = { __typename?: 'Query', appConfigCollection?: { __typename?: 'AppConfigCollection', items: Array<{ __typename?: 'AppConfig', name?: string | null, privacyPolicy?: string | null, termsAndConditions?: string | null } | null> } | null };

export type UseFavoriteDemoItemListCreateMutationMutationVariables = Exact<{
  input: CreateFavoriteContentfulDemoItemMutationInput;
}>;


export type UseFavoriteDemoItemListCreateMutationMutation = { __typename?: 'ApiMutation', createFavoriteContentfulDemoItem?: { __typename?: 'CreateFavoriteContentfulDemoItemMutationPayload', contentfulDemoItemFavoriteEdge?: { __typename?: 'ContentfulDemoItemFavoriteEdge', node?: { __typename?: 'ContentfulDemoItemFavoriteType', id: string, item: { __typename?: 'ContentfulDemoItemType', pk?: string | null } } | null } | null } | null };

export type UseFavoriteDemoItem_ItemFragment = { __typename?: 'ContentfulDemoItemFavoriteType', id: string, item: { __typename?: 'ContentfulDemoItemType', pk?: string | null } } & { ' $fragmentName'?: 'UseFavoriteDemoItem_ItemFragment' };

export type UseFavoriteDemoItemListDeleteMutationMutationVariables = Exact<{
  input: DeleteFavoriteContentfulDemoItemMutationInput;
}>;


export type UseFavoriteDemoItemListDeleteMutationMutation = { __typename?: 'ApiMutation', deleteFavoriteContentfulDemoItem?: { __typename?: 'DeleteFavoriteContentfulDemoItemMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type UseFavoriteDemoItemListQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type UseFavoriteDemoItemListQueryQuery = { __typename?: 'Query', allContentfulDemoItemFavorites?: { __typename?: 'ContentfulDemoItemFavoriteConnection', edges: Array<{ __typename?: 'ContentfulDemoItemFavoriteEdge', node?: (
        { __typename?: 'ContentfulDemoItemFavoriteType', id: string }
        & { ' $fragmentRefs'?: { 'UseFavoriteDemoItem_ItemFragment': UseFavoriteDemoItem_ItemFragment } }
      ) | null } | null> } | null };

export type DemoItemQueryQueryVariables = Exact<{
  id: Scalars['String']['input'];
}>;


export type DemoItemQueryQuery = { __typename?: 'Query', demoItem?: { __typename?: 'DemoItem', title?: string | null, description?: string | null, image?: { __typename?: 'Asset', url?: string | null, title?: string | null, description?: string | null } | null } | null };

export type DemoItemListItemFragmentFragment = { __typename?: 'DemoItem', title?: string | null, image?: { __typename?: 'Asset', title?: string | null, url?: string | null } | null } & { ' $fragmentName'?: 'DemoItemListItemFragmentFragment' };

export type DemoItemsAllQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type DemoItemsAllQueryQuery = { __typename?: 'Query', demoItemCollection?: { __typename?: 'DemoItemCollection', items: Array<(
      { __typename?: 'DemoItem', sys: { __typename?: 'Sys', id: string } }
      & { ' $fragmentRefs'?: { 'DemoItemListItemFragmentFragment': DemoItemListItemFragmentFragment } }
    ) | null> } | null };

export type AddCrudDemoItemMutationMutationVariables = Exact<{
  input: CreateCrudDemoItemMutationInput;
}>;


export type AddCrudDemoItemMutationMutation = { __typename?: 'ApiMutation', createCrudDemoItem?: { __typename?: 'CreateCrudDemoItemMutationPayload', crudDemoItemEdge?: { __typename?: 'CrudDemoItemEdge', node?: { __typename?: 'CrudDemoItemType', id: string, name: string } | null } | null } | null };

export type CrudDemoItemDetailsQueryQueryVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type CrudDemoItemDetailsQueryQuery = { __typename?: 'Query', crudDemoItem?: { __typename?: 'CrudDemoItemType', id: string, name: string } | null };

export type CrudDemoItemListQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  first?: InputMaybe<Scalars['Int']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
  last?: InputMaybe<Scalars['Int']['input']>;
  before?: InputMaybe<Scalars['String']['input']>;
}>;


export type CrudDemoItemListQueryQuery = { __typename?: 'Query', allCrudDemoItems?: { __typename?: 'CrudDemoItemConnection', edges: Array<{ __typename?: 'CrudDemoItemEdge', node?: (
        { __typename?: 'CrudDemoItemType', id: string }
        & { ' $fragmentRefs'?: { 'CrudDemoItemListItemFragment': CrudDemoItemListItemFragment } }
      ) | null } | null>, pageCursors?: (
      { __typename?: 'PageCursors' }
      & { ' $fragmentRefs'?: { 'PageCursorsFragmentFragment': PageCursorsFragmentFragment } }
    ) | null } | null };

export type CrudDemoItemListItemTestQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type CrudDemoItemListItemTestQueryQuery = { __typename?: 'Query', item?: (
    { __typename?: 'CrudDemoItemType' }
    & { ' $fragmentRefs'?: { 'CrudDemoItemListItemFragment': CrudDemoItemListItemFragment } }
  ) | null };

export type CrudDemoItemListItemDeleteMutationMutationVariables = Exact<{
  input: DeleteCrudDemoItemMutationInput;
}>;


export type CrudDemoItemListItemDeleteMutationMutation = { __typename?: 'ApiMutation', deleteCrudDemoItem?: { __typename?: 'DeleteCrudDemoItemMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type CrudDemoItemListItemFragment = { __typename?: 'CrudDemoItemType', id: string, name: string } & { ' $fragmentName'?: 'CrudDemoItemListItemFragment' };

export type CrudDemoItemListItemDefaultStoryQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type CrudDemoItemListItemDefaultStoryQueryQuery = { __typename?: 'Query', item?: (
    { __typename?: 'CrudDemoItemType' }
    & { ' $fragmentRefs'?: { 'CrudDemoItemListItemFragment': CrudDemoItemListItemFragment } }
  ) | null };

export type EditCrudDemoItemQueryQueryVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type EditCrudDemoItemQueryQuery = { __typename?: 'Query', crudDemoItem?: { __typename?: 'CrudDemoItemType', id: string, name: string } | null };

export type EditCrudDemoItemContentMutationMutationVariables = Exact<{
  input: UpdateCrudDemoItemMutationInput;
}>;


export type EditCrudDemoItemContentMutationMutation = { __typename?: 'ApiMutation', updateCrudDemoItem?: { __typename?: 'UpdateCrudDemoItemMutationPayload', crudDemoItem?: { __typename?: 'CrudDemoItemType', id: string, name: string } | null } | null };

export type DocumentListItemFragment = { __typename?: 'DocumentDemoItemType', id: string, createdAt: any, file?: { __typename?: 'FileFieldType', url?: string | null, name?: string | null } | null } & { ' $fragmentName'?: 'DocumentListItemFragment' };

export type DocumentsListQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type DocumentsListQueryQuery = { __typename?: 'Query', allDocumentDemoItems?: { __typename?: 'DocumentDemoItemConnection', edges: Array<{ __typename?: 'DocumentDemoItemEdge', node?: (
        { __typename?: 'DocumentDemoItemType', id: string }
        & { ' $fragmentRefs'?: { 'DocumentListItemFragment': DocumentListItemFragment } }
      ) | null } | null> } | null };

export type DocumentsListCreateMutationMutationVariables = Exact<{
  input: CreateDocumentDemoItemMutationInput;
}>;


export type DocumentsListCreateMutationMutation = { __typename?: 'ApiMutation', createDocumentDemoItem?: { __typename?: 'CreateDocumentDemoItemMutationPayload', documentDemoItemEdge?: { __typename?: 'DocumentDemoItemEdge', node?: (
        { __typename?: 'DocumentDemoItemType', id: string }
        & { ' $fragmentRefs'?: { 'DocumentListItemFragment': DocumentListItemFragment } }
      ) | null } | null } | null };

export type DocumentsDeleteMutationMutationVariables = Exact<{
  input: DeleteDocumentDemoItemMutationInput;
}>;


export type DocumentsDeleteMutationMutation = { __typename?: 'ApiMutation', deleteDocumentDemoItem?: { __typename?: 'DeleteDocumentDemoItemMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type StripePaymentIntentFragmentFragment = { __typename?: 'StripePaymentIntentType', id: string, amount: any, clientSecret: string, currency: string, pk?: string | null } & { ' $fragmentName'?: 'StripePaymentIntentFragmentFragment' };

export type StripeCreatePaymentIntentMutation_MutationVariables = Exact<{
  input: CreatePaymentIntentMutationInput;
}>;


export type StripeCreatePaymentIntentMutation_Mutation = { __typename?: 'ApiMutation', createPaymentIntent?: { __typename?: 'CreatePaymentIntentMutationPayload', paymentIntent?: (
      { __typename?: 'StripePaymentIntentType', id: string, amount: any, clientSecret: string, currency: string, pk?: string | null }
      & { ' $fragmentRefs'?: { 'StripePaymentIntentFragmentFragment': StripePaymentIntentFragmentFragment } }
    ) | null } | null };

export type StripeUpdatePaymentIntentMutation_MutationVariables = Exact<{
  input: UpdatePaymentIntentMutationInput;
}>;


export type StripeUpdatePaymentIntentMutation_Mutation = { __typename?: 'ApiMutation', updatePaymentIntent?: { __typename?: 'UpdatePaymentIntentMutationPayload', paymentIntent?: (
      { __typename?: 'StripePaymentIntentType', id: string, amount: any, clientSecret: string, currency: string, pk?: string | null }
      & { ' $fragmentRefs'?: { 'StripePaymentIntentFragmentFragment': StripePaymentIntentFragmentFragment } }
    ) | null } | null };

export type StripePaymentMethodFragmentFragment = { __typename?: 'StripePaymentMethodType', id: string, pk?: string | null, type: DjstripePaymentMethodTypeChoices, card?: any | null, billingDetails?: any | null } & { ' $fragmentName'?: 'StripePaymentMethodFragmentFragment' };

export type StripeSubscriptionQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type StripeSubscriptionQueryQuery = { __typename?: 'Query', allPaymentMethods?: { __typename?: 'PaymentMethodConnection', edges: Array<{ __typename?: 'PaymentMethodEdge', cursor: string, node?: (
        { __typename: 'StripePaymentMethodType', id: string, pk?: string | null, type: DjstripePaymentMethodTypeChoices, card?: any | null, billingDetails?: any | null }
        & { ' $fragmentRefs'?: { 'StripePaymentMethodFragmentFragment': StripePaymentMethodFragmentFragment } }
      ) | null } | null>, pageInfo: { __typename?: 'PageInfo', endCursor?: string | null, hasNextPage: boolean } } | null, activeSubscription?: (
    { __typename: 'SubscriptionScheduleType', id: string }
    & { ' $fragmentRefs'?: { 'SubscriptionActiveSubscriptionFragmentFragment': SubscriptionActiveSubscriptionFragmentFragment } }
  ) | null };

export type StripeDeletePaymentMethodMutationMutationVariables = Exact<{
  input: DeletePaymentMethodMutationInput;
}>;


export type StripeDeletePaymentMethodMutationMutation = { __typename?: 'ApiMutation', deletePaymentMethod?: { __typename?: 'DeletePaymentMethodMutationPayload', deletedIds?: Array<string | null> | null, activeSubscription?: { __typename?: 'SubscriptionScheduleType', defaultPaymentMethod?: (
        { __typename?: 'StripePaymentMethodType' }
        & { ' $fragmentRefs'?: { 'StripePaymentMethodFragmentFragment': StripePaymentMethodFragmentFragment } }
      ) | null } | null } | null };

export type StripeUpdateDefaultPaymentMethodMutationMutationVariables = Exact<{
  input: UpdateDefaultPaymentMethodMutationInput;
}>;


export type StripeUpdateDefaultPaymentMethodMutationMutation = { __typename?: 'ApiMutation', updateDefaultPaymentMethod?: { __typename?: 'UpdateDefaultPaymentMethodMutationPayload', activeSubscription?: (
      { __typename?: 'SubscriptionScheduleType', id: string }
      & { ' $fragmentRefs'?: { 'SubscriptionActiveSubscriptionFragmentFragment': SubscriptionActiveSubscriptionFragmentFragment } }
    ) | null, paymentMethodEdge?: { __typename?: 'PaymentMethodEdge', node?: (
        { __typename?: 'StripePaymentMethodType', id: string }
        & { ' $fragmentRefs'?: { 'StripePaymentMethodFragmentFragment': StripePaymentMethodFragmentFragment } }
      ) | null } | null } | null };

export type SubscriptionActiveSubscriptionFragmentFragment = { __typename?: 'SubscriptionScheduleType', canActivateTrial?: boolean | null, phases?: Array<{ __typename?: 'SubscriptionSchedulePhaseType', startDate?: any | null, endDate?: string | null, trialEnd?: string | null, item?: { __typename?: 'SubscriptionSchedulePhaseItemType', quantity?: number | null, price?: { __typename?: 'StripePriceType', pk?: string | null, unitAmount?: any | null, id: string, product: { __typename?: 'StripeProductType', id: string, name: string } } | null } | null } | null> | null, subscription?: { __typename?: 'StripeSubscriptionType', startDate?: any | null, trialEnd?: any | null, trialStart?: any | null, id: string } | null, defaultPaymentMethod?: (
    { __typename?: 'StripePaymentMethodType', id: string }
    & { ' $fragmentRefs'?: { 'StripePaymentMethodFragment_Fragment': StripePaymentMethodFragment_Fragment } }
  ) | null } & { ' $fragmentName'?: 'SubscriptionActiveSubscriptionFragmentFragment' };

export type SubscriptionPlanItemFragmentFragment = { __typename?: 'SubscriptionPlanType', id: string, pk?: string | null, amount?: any | null, product?: { __typename?: 'StripeProductType', id: string, name: string } | null } & { ' $fragmentName'?: 'SubscriptionPlanItemFragmentFragment' };

export type SubscriptionActiveSubscriptionDetailsFragmentFragment = { __typename?: 'SubscriptionScheduleType', canActivateTrial?: boolean | null, phases?: Array<{ __typename?: 'SubscriptionSchedulePhaseType', startDate?: any | null, endDate?: string | null, trialEnd?: string | null, item?: { __typename?: 'SubscriptionSchedulePhaseItemType', quantity?: number | null, price?: (
        { __typename?: 'StripePriceType', id: string }
        & { ' $fragmentRefs'?: { 'SubscriptionPriceItemFragmentFragment': SubscriptionPriceItemFragmentFragment } }
      ) | null } | null } | null> | null, subscription?: { __typename?: 'StripeSubscriptionType', startDate?: any | null, trialEnd?: any | null, trialStart?: any | null, id: string } | null, defaultPaymentMethod?: (
    { __typename?: 'StripePaymentMethodType', id: string }
    & { ' $fragmentRefs'?: { 'StripePaymentMethodFragment_Fragment': StripePaymentMethodFragment_Fragment } }
  ) | null } & { ' $fragmentName'?: 'SubscriptionActiveSubscriptionDetailsFragmentFragment' };

export type StripePaymentMethodFragment_Fragment = { __typename?: 'StripePaymentMethodType', id: string, pk?: string | null, type: DjstripePaymentMethodTypeChoices, card?: any | null, billingDetails?: any | null } & { ' $fragmentName'?: 'StripePaymentMethodFragment_Fragment' };

export type SubscriptionActivePlanDetailsQuery_QueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type SubscriptionActivePlanDetailsQuery_Query = { __typename?: 'Query', activeSubscription?: (
    { __typename?: 'SubscriptionScheduleType', id: string }
    & { ' $fragmentRefs'?: { 'SubscriptionActiveSubscriptionFragmentFragment': SubscriptionActiveSubscriptionFragmentFragment } }
  ) | null };

export type SubscriptionCancelActiveSubscriptionMutationMutationVariables = Exact<{
  input: CancelActiveSubscriptionMutationInput;
}>;


export type SubscriptionCancelActiveSubscriptionMutationMutation = { __typename?: 'ApiMutation', cancelActiveSubscription?: { __typename?: 'CancelActiveSubscriptionMutationPayload', subscriptionSchedule?: (
      { __typename?: 'SubscriptionScheduleType', id: string }
      & { ' $fragmentRefs'?: { 'SubscriptionActiveSubscriptionFragmentFragment': SubscriptionActiveSubscriptionFragmentFragment } }
    ) | null } | null };

export type StripeCreateSetupIntentMutation_MutationVariables = Exact<{
  input: CreateSetupIntentMutationInput;
}>;


export type StripeCreateSetupIntentMutation_Mutation = { __typename?: 'ApiMutation', createSetupIntent?: { __typename?: 'CreateSetupIntentMutationPayload', setupIntent?: (
      { __typename?: 'StripeSetupIntentType', id: string }
      & { ' $fragmentRefs'?: { 'StripeSetupIntentFragmentFragment': StripeSetupIntentFragmentFragment } }
    ) | null } | null };

export type StripeSetupIntentFragmentFragment = { __typename?: 'StripeSetupIntentType', id: string, clientSecret: string } & { ' $fragmentName'?: 'StripeSetupIntentFragmentFragment' };

export type SubscriptionChangeActiveSubscriptionMutationMutationVariables = Exact<{
  input: ChangeActiveSubscriptionMutationInput;
}>;


export type SubscriptionChangeActiveSubscriptionMutationMutation = { __typename?: 'ApiMutation', changeActiveSubscription?: { __typename?: 'ChangeActiveSubscriptionMutationPayload', subscriptionSchedule?: (
      { __typename?: 'SubscriptionScheduleType', id: string }
      & { ' $fragmentRefs'?: { 'SubscriptionActiveSubscriptionFragmentFragment': SubscriptionActiveSubscriptionFragmentFragment } }
    ) | null } | null };

export type SubscriptionPlansAllQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type SubscriptionPlansAllQueryQuery = { __typename?: 'Query', allSubscriptionPlans?: { __typename?: 'StripePriceConnection', edges: Array<{ __typename?: 'StripePriceEdge', node?: (
        { __typename?: 'StripePriceType', id: string, pk?: string | null, unitAmount?: any | null, product: { __typename?: 'StripeProductType', id: string, name: string } }
        & { ' $fragmentRefs'?: { 'SubscriptionPriceItemFragmentFragment': SubscriptionPriceItemFragmentFragment } }
      ) | null } | null> } | null };

export type SubscriptionPriceItemFragmentFragment = { __typename?: 'StripePriceType', id: string, pk?: string | null, unitAmount?: any | null, product: { __typename?: 'StripeProductType', id: string, name: string } } & { ' $fragmentName'?: 'SubscriptionPriceItemFragmentFragment' };

export type StripeAllChargesQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type StripeAllChargesQueryQuery = { __typename?: 'Query', allCharges?: { __typename?: 'ChargeConnection', edges: Array<{ __typename?: 'ChargeEdge', node?: (
        { __typename?: 'StripeChargeType', id: string }
        & { ' $fragmentRefs'?: { 'StripeChargeFragmentFragment': StripeChargeFragmentFragment } }
      ) | null } | null> } | null };

export type StripeChargeFragmentFragment = { __typename?: 'StripeChargeType', id: string, created?: any | null, billingDetails?: any | null, amount: any, paymentMethod?: (
    { __typename?: 'StripePaymentMethodType', id: string }
    & { ' $fragmentRefs'?: { 'StripePaymentMethodFragmentFragment': StripePaymentMethodFragmentFragment } }
  ) | null, invoice?: { __typename?: 'StripeInvoiceType', id: string, subscription?: { __typename?: 'StripeSubscriptionType', plan?: (
        { __typename?: 'SubscriptionPlanType' }
        & { ' $fragmentRefs'?: { 'SubscriptionPlanItemFragmentFragment': SubscriptionPlanItemFragmentFragment } }
      ) | null } | null } | null } & { ' $fragmentName'?: 'StripeChargeFragmentFragment' };

export type GenerateSaasIdeasMutationMutationVariables = Exact<{
  input: GenerateSaasIdeasMutationInput;
}>;


export type GenerateSaasIdeasMutationMutation = { __typename?: 'ApiMutation', generateSaasIdeas?: { __typename?: 'GenerateSaasIdeasMutationPayload', response?: string | null } | null };

export type NotificationMutationMutationVariables = Exact<{
  input: UpdateNotificationMutationInput;
}>;


export type NotificationMutationMutation = { __typename?: 'ApiMutation', updateNotification?: { __typename?: 'UpdateNotificationMutationPayload', hasUnreadNotifications?: boolean | null, unreadNotificationsCount?: number | null, notificationEdge?: { __typename?: 'NotificationEdge', node?: { __typename?: 'NotificationType', id: string, readAt?: any | null } | null } | null } | null };

export type NotificationsListQueryQueryVariables = Exact<{
  count?: InputMaybe<Scalars['Int']['input']>;
  cursor?: InputMaybe<Scalars['String']['input']>;
}>;


export type NotificationsListQueryQuery = (
  { __typename?: 'Query' }
  & { ' $fragmentRefs'?: { 'NotificationsListContentFragmentFragment': NotificationsListContentFragmentFragment;'NotificationsButtonContentFragment': NotificationsButtonContentFragment } }
);

export type NotificationsListContentFragmentFragment = { __typename?: 'Query', hasUnreadNotifications?: boolean | null, allNotifications?: { __typename?: 'NotificationConnection', edges: Array<{ __typename?: 'NotificationEdge', node?: (
        { __typename?: 'NotificationType', id: string }
        & { ' $fragmentRefs'?: { 'NotificationsListItemFragmentFragment': NotificationsListItemFragmentFragment } }
      ) | null } | null>, pageInfo: { __typename?: 'PageInfo', endCursor?: string | null, hasNextPage: boolean } } | null } & { ' $fragmentName'?: 'NotificationsListContentFragmentFragment' };

export type NotificationsListItemFragmentFragment = { __typename?: 'NotificationType', id: string, data?: any | null, createdAt: any, readAt?: any | null, type: string, issuer?: { __typename?: 'UserType', id: string, avatar?: string | null, email: string } | null } & { ' $fragmentName'?: 'NotificationsListItemFragmentFragment' };

export type NotificationsButtonContentFragment = { __typename?: 'Query', hasUnreadNotifications?: boolean | null, unreadNotificationsCount?: number | null } & { ' $fragmentName'?: 'NotificationsButtonContentFragment' };

export type NotificationCreatedSubscriptionSubscriptionVariables = Exact<{ [key: string]: never; }>;


export type NotificationCreatedSubscriptionSubscription = { __typename?: 'ApiSubscription', notificationCreated?: { __typename?: 'NotificationCreatedSubscription', notification?: (
      { __typename?: 'NotificationType' }
      & { ' $fragmentRefs'?: { 'NotificationsListItemFragmentFragment': NotificationsListItemFragmentFragment } }
    ) | null } | null };

export type NotificationsListMarkAsReadMutationMutationVariables = Exact<{
  input: MarkReadAllNotificationsMutationInput;
}>;


export type NotificationsListMarkAsReadMutationMutation = { __typename?: 'ApiMutation', markReadAllNotifications?: { __typename?: 'MarkReadAllNotificationsMutationPayload', ok?: boolean | null, hasUnreadNotifications?: boolean | null, unreadNotificationsCount?: number | null } | null };

export type PasskeysQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type PasskeysQueryQuery = { __typename?: 'Query', myPasskeys?: { __typename?: 'PasskeyConnection', edges: Array<{ __typename?: 'PasskeyEdge', node?: { __typename?: 'PasskeyType', id: string, name: string, authenticatorType: string, transports: any, isActive: boolean, lastUsedAt?: any | null, useCount: number, createdAt: any } | null } | null> } | null };

export type RenameUserPasskeyMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  name: Scalars['String']['input'];
}>;


export type RenameUserPasskeyMutation = { __typename?: 'ApiMutation', renamePasskey?: { __typename?: 'RenamePasskeyMutation', passkey?: { __typename?: 'PasskeyType', id: string, name: string } | null } | null };

export type DeletePasskeyMutationVariables = Exact<{
  input: DeletePasskeyMutationInput;
}>;


export type DeletePasskeyMutation = { __typename?: 'ApiMutation', deletePasskey?: { __typename?: 'DeletePasskeyMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type ScimTokensQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type ScimTokensQueryQuery = { __typename?: 'Query', scimTokens?: { __typename?: 'SCIMTokenConnection', edges: Array<{ __typename?: 'SCIMTokenEdge', node?: { __typename?: 'SCIMTokenType', id: string, name: string, tokenPrefix: string, isActive: boolean, expiresAt?: any | null, lastUsedAt?: any | null, lastUsedIp?: string | null, requestCount: number, createdAt: any } | null } | null> } | null };

export type CreateScimTokenMutationVariables = Exact<{
  input: CreateScimTokenMutationInput;
}>;


export type CreateScimTokenMutation = { __typename?: 'ApiMutation', createScimToken?: { __typename?: 'CreateSCIMTokenMutationPayload', rawToken?: string | null, scimToken?: { __typename?: 'SCIMTokenType', id: string, name: string, tokenPrefix: string } | null } | null };

export type RevokeScimTokenOpMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type RevokeScimTokenOpMutation = { __typename?: 'ApiMutation', revokeScimToken?: { __typename?: 'RevokeSCIMTokenMutation', ok?: boolean | null } | null };

export type SsoConnectionsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type SsoConnectionsQueryQuery = { __typename?: 'Query', ssoConnections?: { __typename?: 'SSOConnectionConnection', edges: Array<{ __typename?: 'SSOConnectionEdge', node?: { __typename?: 'SSOConnectionType', id: string, name: string, connectionType: SsoTenantSsoConnectionConnectionTypeChoices, status: SsoTenantSsoConnectionStatusChoices, allowedDomains: any, jitProvisioningEnabled: boolean, samlEntityId: string, samlSsoUrl: string, oidcIssuer: string, oidcClientId: string, lastLoginAt?: any | null, loginCount: number, createdAt: any, spMetadataUrl?: string | null } | null } | null> } | null };

export type CreateSsoConnectionMutationVariables = Exact<{
  input: CreateSsoConnectionMutationInput;
}>;


export type CreateSsoConnectionMutation = { __typename?: 'ApiMutation', createSsoConnection?: { __typename?: 'CreateSSOConnectionMutationPayload', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, name: string, connectionType: SsoTenantSsoConnectionConnectionTypeChoices, status: SsoTenantSsoConnectionStatusChoices } | null } | null };

export type UpdateSsoConnectionMutationVariables = Exact<{
  input: UpdateSsoConnectionMutationInput;
}>;


export type UpdateSsoConnectionMutation = { __typename?: 'ApiMutation', updateSsoConnection?: { __typename?: 'UpdateSSOConnectionMutationPayload', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, name: string, connectionType: SsoTenantSsoConnectionConnectionTypeChoices, status: SsoTenantSsoConnectionStatusChoices } | null } | null };

export type ActivateSsoConnectionMutationVariables = Exact<{
  input: ActivateSsoConnectionMutationInput;
}>;


export type ActivateSsoConnectionMutation = { __typename?: 'ApiMutation', activateSsoConnection?: { __typename?: 'ActivateSSOConnectionMutationPayload', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, status: SsoTenantSsoConnectionStatusChoices } | null } | null };

export type DeactivateSsoConnectionOpMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type DeactivateSsoConnectionOpMutation = { __typename?: 'ApiMutation', deactivateSsoConnection?: { __typename?: 'DeactivateSSOConnectionMutation', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, status: SsoTenantSsoConnectionStatusChoices } | null } | null };

export type DeleteSsoConnectionMutationVariables = Exact<{
  input: DeleteSsoConnectionMutationInput;
}>;


export type DeleteSsoConnectionMutation = { __typename?: 'ApiMutation', deleteSsoConnection?: { __typename?: 'DeleteSSOConnectionMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type SessionsQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type SessionsQueryQuery = { __typename?: 'Query', mySessions?: { __typename?: 'SSOSessionConnection', edges: Array<{ __typename?: 'SSOSessionEdge', node?: { __typename?: 'SSOSessionType', id: string, sessionId: string, deviceName: string, deviceType: string, browser: string, operatingSystem: string, ipAddress?: string | null, location: string, isActive: boolean, isCurrent?: boolean | null, lastActivityAt: any, expiresAt: any, createdAt: any } | null } | null> } | null };

export type RevokeSessionOpMutationVariables = Exact<{
  sessionId: Scalars['String']['input'];
  reason?: InputMaybe<Scalars['String']['input']>;
}>;


export type RevokeSessionOpMutation = { __typename?: 'ApiMutation', revokeSession?: { __typename?: 'RevokeSessionMutation', ok?: boolean | null } | null };

export type RevokeAllSessionsOpMutationVariables = Exact<{ [key: string]: never; }>;


export type RevokeAllSessionsOpMutation = { __typename?: 'ApiMutation', revokeAllSessions?: { __typename?: 'RevokeAllSessionsMutation', ok?: boolean | null, revokedCount?: number | null } | null };

export type DeleteTenantMutationMutationVariables = Exact<{
  input: DeleteTenantMutationInput;
}>;


export type DeleteTenantMutationMutation = { __typename?: 'ApiMutation', deleteTenant?: { __typename?: 'DeleteTenantMutationPayload', deletedIds?: Array<string | null> | null, clientMutationId?: string | null } | null };

export type UpdateTenantMembershipMutationMutationVariables = Exact<{
  input: UpdateTenantMembershipMutationInput;
}>;


export type UpdateTenantMembershipMutationMutation = { __typename?: 'ApiMutation', updateTenantMembership?: { __typename?: 'UpdateTenantMembershipMutationPayload', tenantMembership?: (
      { __typename?: 'TenantMembershipType' }
      & { ' $fragmentRefs'?: { 'CommonQueryMembershipFragmentFragment': CommonQueryMembershipFragmentFragment } }
    ) | null } | null };

export type DeleteTenantMembershipMutationMutationVariables = Exact<{
  input: DeleteTenantMembershipMutationInput;
}>;


export type DeleteTenantMembershipMutationMutation = { __typename?: 'ApiMutation', deleteTenantMembership?: { __typename?: 'DeleteTenantMembershipMutationPayload', deletedIds?: Array<string | null> | null, clientMutationId?: string | null } | null };

export type ResendTenantInvitationMutationMutationVariables = Exact<{
  input: ResendTenantInvitationMutationInput;
}>;


export type ResendTenantInvitationMutationMutation = { __typename?: 'ApiMutation', resendTenantInvitation?: { __typename?: 'ResendTenantInvitationMutationPayload', ok?: boolean | null } | null };

export type TenantMembersListQueryQueryVariables = Exact<{
  id: Scalars['ID']['input'];
}>;


export type TenantMembersListQueryQuery = { __typename?: 'Query', tenant?: { __typename?: 'TenantType', userMemberships?: Array<{ __typename?: 'TenantMembershipType', id: string, role?: TenantUserRole | null, invitationAccepted?: boolean | null, inviteeEmailAddress?: string | null, userId?: string | null, firstName?: string | null, lastName?: string | null, userEmail?: string | null, avatar?: string | null, organizationRoles?: Array<{ __typename?: 'OrganizationRoleType', id: string, name: string, color?: RoleColor | null, isSystemRole?: boolean | null, isOwnerRole?: boolean | null } | null> | null } | null> | null } | null };

export type SsoDiscoverQueryVariables = Exact<{
  email: Scalars['String']['input'];
}>;


export type SsoDiscoverQuery = { __typename?: 'Query', ssoDiscover?: { __typename?: 'SSODiscoveryResultType', ssoAvailable?: boolean | null, requireSso?: boolean | null, connections?: Array<{ __typename?: 'SSODiscoveryConnectionType', id?: string | null, name?: string | null, type?: string | null, tenantId?: string | null, tenantName?: string | null, loginUrl?: string | null } | null> | null } | null };

export type TenantAuditLogsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  eventType?: InputMaybe<Scalars['String']['input']>;
  userEmail?: InputMaybe<Scalars['String']['input']>;
  success?: InputMaybe<Scalars['Boolean']['input']>;
  startDate?: InputMaybe<Scalars['String']['input']>;
  endDate?: InputMaybe<Scalars['String']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
  first?: InputMaybe<Scalars['Int']['input']>;
}>;


export type TenantAuditLogsQueryQuery = { __typename?: 'Query', ssoAuditLogs?: { __typename?: 'SSOAuditLogConnection', edges: Array<{ __typename?: 'SSOAuditLogEdge', node?: { __typename?: 'SSOAuditLogType', id: string, eventType: SsoSsoAuditLogEventTypeChoices, eventDescription: string, userEmail?: string | null, connectionName?: string | null, ipAddress?: string | null, success: boolean, errorMessage: string, metadata: any, createdAt: any } | null } | null>, pageInfo: { __typename?: 'PageInfo', hasNextPage: boolean, hasPreviousPage: boolean, startCursor?: string | null, endCursor?: string | null } } | null };

export type TenantPasskeysQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  search?: InputMaybe<Scalars['String']['input']>;
}>;


export type TenantPasskeysQueryQuery = { __typename?: 'Query', tenantPasskeys?: Array<{ __typename?: 'TenantPasskeyType', id?: string | null, name?: string | null, authenticatorType?: string | null, createdAt?: any | null, lastUsedAt?: any | null, useCount?: number | null, userEmail?: string | null, userName?: string | null } | null> | null };

export type MyPasskeysQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type MyPasskeysQueryQuery = { __typename?: 'Query', myPasskeys?: { __typename?: 'PasskeyConnection', edges: Array<{ __typename?: 'PasskeyEdge', node?: { __typename?: 'PasskeyType', id: string, name: string, authenticatorType: string, createdAt: any, lastUsedAt?: any | null, useCount: number } | null } | null> } | null };

export type TenantSecurityDeletePasskeyMutationVariables = Exact<{
  input: DeletePasskeyMutationInput;
}>;


export type TenantSecurityDeletePasskeyMutation = { __typename?: 'ApiMutation', deletePasskey?: { __typename?: 'DeletePasskeyMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type TenantSecurityDeleteTenantPasskeyMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type TenantSecurityDeleteTenantPasskeyMutation = { __typename?: 'ApiMutation', deleteTenantPasskey?: { __typename?: 'DeleteTenantPasskeyMutation', ok?: boolean | null } | null };

export type TenantScimTokensQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type TenantScimTokensQueryQuery = { __typename?: 'Query', scimTokens?: { __typename?: 'SCIMTokenConnection', edges: Array<{ __typename?: 'SCIMTokenEdge', node?: { __typename?: 'SCIMTokenType', id: string, name: string, tokenPrefix: string, isActive: boolean, expiresAt?: any | null, lastUsedAt?: any | null, lastUsedIp?: string | null, requestCount: number, createdAt: any } | null } | null> } | null };

export type TenantSecurityCreateScimTokenMutationVariables = Exact<{
  input: CreateScimTokenMutationInput;
}>;


export type TenantSecurityCreateScimTokenMutation = { __typename?: 'ApiMutation', createScimToken?: { __typename?: 'CreateSCIMTokenMutationPayload', rawToken?: string | null, scimToken?: { __typename?: 'SCIMTokenType', id: string, name: string, tokenPrefix: string } | null } | null };

export type TenantSecurityRevokeScimTokenMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type TenantSecurityRevokeScimTokenMutation = { __typename?: 'ApiMutation', revokeScimToken?: { __typename?: 'RevokeSCIMTokenMutation', ok?: boolean | null } | null };

export type TenantSecuritySsoConnectionsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type TenantSecuritySsoConnectionsQueryQuery = { __typename?: 'Query', ssoConnections?: { __typename?: 'SSOConnectionConnection', edges: Array<{ __typename?: 'SSOConnectionEdge', node?: { __typename?: 'SSOConnectionType', id: string, name: string, connectionType: SsoTenantSsoConnectionConnectionTypeChoices, status: SsoTenantSsoConnectionStatusChoices, allowedDomains: any, enforceSso: boolean, jitProvisioningEnabled: boolean, samlEntityId: string, samlSsoUrl: string, oidcIssuer: string, oidcClientId: string, lastLoginAt?: any | null, loginCount: number, createdAt: any, spMetadataUrl?: string | null, spAcsUrl?: string | null, spEntityId?: string | null, oidcCallbackUrl?: string | null, oidcLoginUrl?: string | null } | null } | null> } | null };

export type TenantSecurityCreateSsoConnectionMutationVariables = Exact<{
  input: CreateSsoConnectionMutationInput;
}>;


export type TenantSecurityCreateSsoConnectionMutation = { __typename?: 'ApiMutation', createSsoConnection?: { __typename?: 'CreateSSOConnectionMutationPayload', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, name: string, connectionType: SsoTenantSsoConnectionConnectionTypeChoices, status: SsoTenantSsoConnectionStatusChoices, spMetadataUrl?: string | null, spAcsUrl?: string | null, spEntityId?: string | null, oidcCallbackUrl?: string | null, oidcLoginUrl?: string | null } | null } | null };

export type TenantSecurityDeleteSsoConnectionMutationVariables = Exact<{
  input: DeleteSsoConnectionMutationInput;
}>;


export type TenantSecurityDeleteSsoConnectionMutation = { __typename?: 'ApiMutation', deleteSsoConnection?: { __typename?: 'DeleteSSOConnectionMutationPayload', deletedIds?: Array<string | null> | null } | null };

export type TenantSecurityActivateSsoConnectionMutationVariables = Exact<{
  input: ActivateSsoConnectionMutationInput;
}>;


export type TenantSecurityActivateSsoConnectionMutation = { __typename?: 'ApiMutation', activateSsoConnection?: { __typename?: 'ActivateSSOConnectionMutationPayload', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, status: SsoTenantSsoConnectionStatusChoices } | null } | null };

export type TenantSecurityDeactivateSsoConnectionMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type TenantSecurityDeactivateSsoConnectionMutation = { __typename?: 'ApiMutation', deactivateSsoConnection?: { __typename?: 'DeactivateSSOConnectionMutation', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, status: SsoTenantSsoConnectionStatusChoices } | null } | null };

export type TenantSecurityUpdateSsoConnectionMutationVariables = Exact<{
  input: UpdateSsoConnectionMutationInput;
}>;


export type TenantSecurityUpdateSsoConnectionMutation = { __typename?: 'ApiMutation', updateSsoConnection?: { __typename?: 'UpdateSSOConnectionMutationPayload', ssoConnection?: { __typename?: 'SSOConnectionType', id: string, name: string, connectionType: SsoTenantSsoConnectionConnectionTypeChoices, status: SsoTenantSsoConnectionStatusChoices, enforceSso: boolean, spMetadataUrl?: string | null, spAcsUrl?: string | null, spEntityId?: string | null, oidcCallbackUrl?: string | null } | null } | null };

export type TenantSecurityTestSsoConnectionMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
}>;


export type TenantSecurityTestSsoConnectionMutation = { __typename?: 'ApiMutation', testSsoConnection?: { __typename?: 'TestSSOConnectionMutation', result?: { __typename?: 'TestSSOConnectionPayload', connectionId?: string | null, connectionName?: string | null, connectionType?: string | null, overallStatus?: string | null, testedAt?: string | null, checks?: Array<{ __typename?: 'TestSSOConnectionCheckType', name?: string | null, status?: string | null, message?: string | null, details?: any | null } | null> | null } | null } | null };

export type TenantFragmentFragment = { __typename?: 'TenantType', id: string, name?: string | null, slug?: string | null, actionLoggingEnabled?: boolean | null, membership: { __typename?: 'TenantMembershipType', role?: TenantUserRole | null, invitationAccepted?: boolean | null } } & { ' $fragmentName'?: 'TenantFragmentFragment' };

export type CurrentTenantQueryQueryVariables = Exact<{
  id: Scalars['ID']['input'];
}>;


export type CurrentTenantQueryQuery = { __typename?: 'Query', tenant?: (
    { __typename?: 'TenantType' }
    & { ' $fragmentRefs'?: { 'TenantFragmentFragment': TenantFragmentFragment } }
  ) | null };

export type AddTenantMutationMutationVariables = Exact<{
  input: CreateTenantMutationInput;
}>;


export type AddTenantMutationMutation = { __typename?: 'ApiMutation', createTenant?: { __typename?: 'CreateTenantMutationPayload', tenantEdge?: { __typename?: 'TenantEdge', node?: { __typename?: 'TenantType', id: string, name?: string | null } | null } | null } | null };

export type AcceptTenantInvitationMutationMutationVariables = Exact<{
  input: AcceptTenantInvitationMutationInput;
}>;


export type AcceptTenantInvitationMutationMutation = { __typename?: 'ApiMutation', acceptTenantInvitation?: { __typename?: 'AcceptTenantInvitationMutationPayload', ok?: boolean | null } | null };

export type DeclineTenantInvitationMutationMutationVariables = Exact<{
  input: DeclineTenantInvitationMutationInput;
}>;


export type DeclineTenantInvitationMutationMutation = { __typename?: 'ApiMutation', declineTenantInvitation?: { __typename?: 'DeclineTenantInvitationMutationPayload', ok?: boolean | null } | null };

export type ActionLogFragmentFragment = { __typename?: 'ActionLogType', id: string, actionType: MultitenancyActionLogActionTypeChoices, entityType: string, entityId: string, entityName: string, actorType: MultitenancyActionLogActorTypeChoices, actorEmail: string, changes?: any | null, metadata?: any | null, createdAt: any } & { ' $fragmentName'?: 'ActionLogFragmentFragment' };

export type AllActionLogsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  first?: InputMaybe<Scalars['Int']['input']>;
  after?: InputMaybe<Scalars['String']['input']>;
  entityType?: InputMaybe<Scalars['String']['input']>;
  actionType?: InputMaybe<Scalars['String']['input']>;
  actorEmail?: InputMaybe<Scalars['String']['input']>;
  fromDatetime?: InputMaybe<Scalars['DateTime']['input']>;
  toDatetime?: InputMaybe<Scalars['DateTime']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
}>;


export type AllActionLogsQueryQuery = { __typename?: 'Query', allActionLogs?: { __typename?: 'ActionLogConnection', totalCount?: number | null, edges: Array<{ __typename?: 'ActionLogEdge', node?: (
        { __typename?: 'ActionLogType' }
        & { ' $fragmentRefs'?: { 'ActionLogFragmentFragment': ActionLogFragmentFragment } }
      ) | null } | null>, pageInfo: { __typename?: 'PageInfo', hasNextPage: boolean, endCursor?: string | null } } | null };

export type UpdateTenantActionLoggingMutationMutationVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  enabled: Scalars['Boolean']['input'];
}>;


export type UpdateTenantActionLoggingMutationMutation = { __typename?: 'ApiMutation', updateTenantActionLogging?: { __typename?: 'UpdateTenantActionLoggingMutation', ok?: boolean | null, tenant?: { __typename?: 'TenantType', id: string, actionLoggingEnabled?: boolean | null } | null } | null };

export type ExportActionLogsMutationMutationVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  entityType?: InputMaybe<Scalars['String']['input']>;
  actionType?: InputMaybe<Scalars['String']['input']>;
  actorEmail?: InputMaybe<Scalars['String']['input']>;
  fromDatetime?: InputMaybe<Scalars['DateTime']['input']>;
  toDatetime?: InputMaybe<Scalars['DateTime']['input']>;
  search?: InputMaybe<Scalars['String']['input']>;
}>;


export type ExportActionLogsMutationMutation = { __typename?: 'ApiMutation', exportActionLogs?: { __typename?: 'ExportActionLogsMutation', ok?: boolean | null, export?: { __typename?: 'ActionLogExportType', id: string, status: MultitenancyActionLogExportStatusChoices } | null } | null };

export type UpdateTenantMutationMutationVariables = Exact<{
  input: UpdateTenantMutationInput;
}>;


export type UpdateTenantMutationMutation = { __typename?: 'ApiMutation', updateTenant?: { __typename?: 'UpdateTenantMutationPayload', tenant?: { __typename?: 'TenantType', id: string, name?: string | null } | null } | null };

export type CreateTenantInvitationMutationMutationVariables = Exact<{
  input: CreateTenantInvitationMutationInput;
}>;


export type CreateTenantInvitationMutationMutation = { __typename?: 'ApiMutation', createTenantInvitation?: { __typename?: 'CreateTenantInvitationMutationPayload', ok?: boolean | null } | null };

export type AllPermissionsQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type AllPermissionsQueryQuery = { __typename?: 'Query', allPermissions?: { __typename?: 'PermissionConnection', edges: Array<{ __typename?: 'PermissionEdge', node?: { __typename?: 'PermissionType', id: string, code: string, name: string, description: string, category?: string | null, categoryLabel?: string | null, categoryDescription?: string | null, sortOrder: number } | null } | null> } | null };

export type AllOrganizationRolesQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type AllOrganizationRolesQueryQuery = { __typename?: 'Query', allOrganizationRoles?: { __typename?: 'OrganizationRoleConnection', edges: Array<{ __typename?: 'OrganizationRoleEdge', node?: { __typename?: 'OrganizationRoleType', id: string, name: string, description: string, color?: RoleColor | null, systemRoleType?: SystemRoleType | null, isSystemRole?: boolean | null, isOwnerRole?: boolean | null, memberCount?: number | null, permissions?: Array<{ __typename?: 'PermissionType', id: string, code: string, name: string, category?: string | null } | null> | null } | null } | null> } | null };

export type OrganizationRoleQueryQueryVariables = Exact<{
  id: Scalars['ID']['input'];
}>;


export type OrganizationRoleQueryQuery = { __typename?: 'Query', organizationRole?: { __typename?: 'OrganizationRoleType', id: string, name: string, description: string, color?: RoleColor | null, systemRoleType?: SystemRoleType | null, isSystemRole?: boolean | null, isOwnerRole?: boolean | null, memberCount?: number | null, permissions?: Array<{ __typename?: 'PermissionType', id: string, code: string, name: string, category?: string | null } | null> | null } | null };

export type CurrentUserPermissionsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type CurrentUserPermissionsQueryQuery = { __typename?: 'Query', currentUserPermissions?: Array<string | null> | null };

export type CurrentUserOrganizationRolesQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type CurrentUserOrganizationRolesQueryQuery = { __typename?: 'Query', currentUserPermissions?: Array<string | null> | null, currentUserOrganizationRoles?: Array<{ __typename?: 'OrganizationRoleType', id: string, name: string, description: string, color?: RoleColor | null, isSystemRole?: boolean | null, isOwnerRole?: boolean | null, permissions?: Array<{ __typename?: 'PermissionType', id: string, code: string, name: string, category?: string | null } | null> | null } | null> | null };

export type CreateOrganizationRoleMutationMutationVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  name: Scalars['String']['input'];
  description?: InputMaybe<Scalars['String']['input']>;
  color?: InputMaybe<RoleColor>;
  permissionIds: Array<InputMaybe<Scalars['ID']['input']>> | InputMaybe<Scalars['ID']['input']>;
}>;


export type CreateOrganizationRoleMutationMutation = { __typename?: 'ApiMutation', createOrganizationRole?: { __typename?: 'CreateOrganizationRoleMutation', ok?: boolean | null, role?: { __typename?: 'OrganizationRoleType', id: string, name: string, description: string, color?: RoleColor | null, memberCount?: number | null, permissions?: Array<{ __typename?: 'PermissionType', id: string, code: string, name: string, category?: string | null } | null> | null } | null } | null };

export type UpdateOrganizationRoleMutationMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
  name?: InputMaybe<Scalars['String']['input']>;
  description?: InputMaybe<Scalars['String']['input']>;
  color?: InputMaybe<RoleColor>;
  permissionIds?: InputMaybe<Array<InputMaybe<Scalars['ID']['input']>> | InputMaybe<Scalars['ID']['input']>>;
}>;


export type UpdateOrganizationRoleMutationMutation = { __typename?: 'ApiMutation', updateOrganizationRole?: { __typename?: 'UpdateOrganizationRoleMutation', ok?: boolean | null, role?: { __typename?: 'OrganizationRoleType', id: string, name: string, description: string, color?: RoleColor | null, memberCount?: number | null, permissions?: Array<{ __typename?: 'PermissionType', id: string, code: string, name: string, category?: string | null } | null> | null } | null } | null };

export type DeleteOrganizationRoleMutationMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
  replacementRoleId?: InputMaybe<Scalars['ID']['input']>;
}>;


export type DeleteOrganizationRoleMutationMutation = { __typename?: 'ApiMutation', deleteOrganizationRole?: { __typename?: 'DeleteOrganizationRoleMutation', ok?: boolean | null, affectedMemberCount?: number | null } | null };

export type AssignRolesToMemberMutationMutationVariables = Exact<{
  membershipId: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
  roleIds: Array<InputMaybe<Scalars['ID']['input']>> | InputMaybe<Scalars['ID']['input']>;
}>;


export type AssignRolesToMemberMutationMutation = { __typename?: 'ApiMutation', assignRolesToMember?: { __typename?: 'AssignRolesToMemberMutation', ok?: boolean | null, membership?: { __typename?: 'TenantMembershipType', id: string, organizationRoles?: Array<{ __typename?: 'OrganizationRoleType', id: string, name: string, color?: RoleColor | null } | null> | null } | null } | null };

export type RemoveRoleFromMemberMutationMutationVariables = Exact<{
  membershipId: Scalars['ID']['input'];
  tenantId: Scalars['ID']['input'];
  roleId: Scalars['ID']['input'];
}>;


export type RemoveRoleFromMemberMutationMutation = { __typename?: 'ApiMutation', removeRoleFromMember?: { __typename?: 'RemoveRoleFromMemberMutation', ok?: boolean | null, membership?: { __typename?: 'TenantMembershipType', id: string, organizationRoles?: Array<{ __typename?: 'OrganizationRoleType', id: string, name: string, color?: RoleColor | null } | null> | null } | null } | null };

export type AuthConfirmUserEmailMutationMutationVariables = Exact<{
  input: ConfirmEmailMutationInput;
}>;


export type AuthConfirmUserEmailMutationMutation = { __typename?: 'ApiMutation', confirm?: { __typename?: 'ConfirmEmailMutationPayload', ok?: boolean | null } | null };

export type DashboardStatsQueryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
}>;


export type DashboardStatsQueryQuery = { __typename?: 'Query', allCrudDemoItems?: { __typename?: 'CrudDemoItemConnection', edges: Array<{ __typename?: 'CrudDemoItemEdge', node?: { __typename?: 'CrudDemoItemType', id: string, name: string, createdBy?: { __typename?: 'CurrentUserType', id: string } | null } | null } | null> } | null, allDocumentDemoItems?: { __typename?: 'DocumentDemoItemConnection', edges: Array<{ __typename?: 'DocumentDemoItemEdge', node?: { __typename?: 'DocumentDemoItemType', id: string, createdAt: any } | null } | null> } | null, allNotifications?: { __typename?: 'NotificationConnection', edges: Array<{ __typename?: 'NotificationEdge', node?: { __typename?: 'NotificationType', id: string, type: string, createdAt: any, readAt?: any | null } | null } | null> } | null, tenant?: { __typename?: 'TenantType', userMemberships?: Array<{ __typename?: 'TenantMembershipType', id: string, role?: TenantUserRole | null, invitationAccepted?: boolean | null } | null> | null } | null };

export type ActiveSessionsQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type ActiveSessionsQueryQuery = { __typename?: 'Query', mySessions?: { __typename?: 'SSOSessionConnection', edges: Array<{ __typename?: 'SSOSessionEdge', node?: { __typename?: 'SSOSessionType', id: string, sessionId: string, deviceName: string, deviceType: string, browser: string, operatingSystem: string, ipAddress?: string | null, location: string, isActive: boolean, isCurrent?: boolean | null, lastActivityAt: any, expiresAt: any, createdAt: any } | null } | null> } | null };

export type RevokeSessionMutationMutationVariables = Exact<{
  sessionId: Scalars['String']['input'];
  reason?: InputMaybe<Scalars['String']['input']>;
}>;


export type RevokeSessionMutationMutation = { __typename?: 'ApiMutation', revokeSession?: { __typename?: 'RevokeSessionMutation', ok?: boolean | null } | null };

export type RevokeAllSessionsMutationMutationVariables = Exact<{ [key: string]: never; }>;


export type RevokeAllSessionsMutationMutation = { __typename?: 'ApiMutation', revokeAllSessions?: { __typename?: 'RevokeAllSessionsMutation', ok?: boolean | null, revokedCount?: number | null } | null };

export type AuthChangePasswordMutationMutationVariables = Exact<{
  input: ChangePasswordMutationInput;
}>;


export type AuthChangePasswordMutationMutation = { __typename?: 'ApiMutation', changePassword?: { __typename?: 'ChangePasswordMutationPayload', access?: string | null, refresh?: string | null } | null };

export type ConnectedAppsQueryQueryVariables = Exact<{ [key: string]: never; }>;


export type ConnectedAppsQueryQuery = { __typename?: 'Query', myConnectedApps: Array<{ __typename?: 'ConnectedAppType', id: string, name: string, shared: boolean, connected: boolean, firstConnectedAt: any, lastUsedAt: any, permissions: Array<{ __typename?: 'AppPermissionType', code: string, kind: string, title: string, description: string, allowed: boolean }> }> };

export type UpdateConnectedAppMutationMutationVariables = Exact<{
  id: Scalars['ID']['input'];
  permission?: InputMaybe<Scalars['String']['input']>;
  allowed?: InputMaybe<Scalars['Boolean']['input']>;
  connected?: InputMaybe<Scalars['Boolean']['input']>;
}>;


export type UpdateConnectedAppMutationMutation = { __typename?: 'ApiMutation', updateConnectedApp?: { __typename?: 'UpdateConnectedAppMutation', connectedApp?: { __typename?: 'ConnectedAppType', id: string, name: string, shared: boolean, connected: boolean, permissions: Array<{ __typename?: 'AppPermissionType', code: string, kind: string, title: string, description: string, allowed: boolean }> } | null } | null };

export type AuthUpdateUserProfileMutationMutationVariables = Exact<{
  input: UpdateCurrentUserMutationInput;
}>;


export type AuthUpdateUserProfileMutationMutation = { __typename?: 'ApiMutation', updateCurrentUser?: { __typename?: 'UpdateCurrentUserMutationPayload', userProfile?: { __typename?: 'UserProfileType', id: string, user: (
        { __typename?: 'CurrentUserType' }
        & { ' $fragmentRefs'?: { 'CommonQueryCurrentUserFragmentFragment': CommonQueryCurrentUserFragmentFragment } }
      ) } | null } | null };

export type LoginFormMutationMutationVariables = Exact<{
  input: ObtainTokenMutationInput;
}>;


export type LoginFormMutationMutation = { __typename?: 'ApiMutation', tokenAuth?: { __typename?: 'ObtainTokenMutationPayload', access?: string | null, refresh?: string | null, otpAuthToken?: string | null } | null };

export type AuthRequestPasswordResetConfirmMutationMutationVariables = Exact<{
  input: PasswordResetConfirmationMutationInput;
}>;


export type AuthRequestPasswordResetConfirmMutationMutation = { __typename?: 'ApiMutation', passwordResetConfirm?: { __typename?: 'PasswordResetConfirmationMutationPayload', ok?: boolean | null } | null };

export type AuthRequestPasswordResetMutationMutationVariables = Exact<{
  input: PasswordResetMutationInput;
}>;


export type AuthRequestPasswordResetMutationMutation = { __typename?: 'ApiMutation', passwordReset?: { __typename?: 'PasswordResetMutationPayload', ok?: boolean | null } | null };

export type AuthSignupMutationMutationVariables = Exact<{
  input: SingUpMutationInput;
}>;


export type AuthSignupMutationMutation = { __typename?: 'ApiMutation', signUp?: { __typename?: 'SingUpMutationPayload', access?: string | null, refresh?: string | null } | null };

export type GenerateOtpMutationVariables = Exact<{
  input: GenerateOtpMutationInput;
}>;


export type GenerateOtpMutation = { __typename?: 'ApiMutation', generateOtp?: { __typename?: 'GenerateOTPMutationPayload', base32?: string | null, otpauthUrl?: string | null } | null };

export type VerifyOtpMutationVariables = Exact<{
  input: VerifyOtpMutationInput;
}>;


export type VerifyOtpMutation = { __typename?: 'ApiMutation', verifyOtp?: { __typename?: 'VerifyOTPMutationPayload', otpVerified?: boolean | null } | null };

export type ValidateOtpMutationVariables = Exact<{
  input: ValidateOtpMutationInput;
}>;


export type ValidateOtpMutation = { __typename?: 'ApiMutation', validateOtp?: { __typename?: 'ValidateOTPMutationPayload', access?: string | null, refresh?: string | null } | null };

export type DisableOtpMutationVariables = Exact<{
  input: DisableOtpMutationInput;
}>;


export type DisableOtpMutation = { __typename?: 'ApiMutation', disableOtp?: { __typename?: 'DisableOTPMutationPayload', ok?: boolean | null } | null };

export type SigmaRailStockPageQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  ticker: Scalars['String']['input'];
  asOfDate?: InputMaybe<Scalars['String']['input']>;
}>;


export type SigmaRailStockPageQuery = { __typename?: 'Query', sigmarailStockSummary?: { __typename?: 'SigmaRailStockSummary', ticker: string, asOfDate?: string | null, requestedAsOfDate?: string | null, latestAvailableDate?: string | null, latestLoadedDate?: string | null, availabilityStatus: string, hasEarlierBars?: boolean | null, names?: { __typename?: 'SigmaRailStockSummaryNames', companyName?: string | null, exchange?: string | null, sector?: string | null, industry?: string | null } | null, listing?: { __typename?: 'SigmaRailStockSummaryListing', isdelisted?: boolean | null, companysite?: string | null, secfilings?: string | null } | null, price?: { __typename?: 'SigmaRailStockSummaryPrice', close?: number | null, sma50d?: number | null, sma200d?: number | null, high52w?: number | null, low52w?: number | null, avgVol50d?: number | null, atr14Pct?: number | null, priceVs52wHigh?: number | null } | null, strength?: { __typename?: 'SigmaRailStockSummaryStrength', perf5d?: number | null, perf1m?: number | null, perf3m?: number | null, perf6m?: number | null, perf1y?: number | null, rsRating?: number | null, industryGroupRank?: number | null } | null, ratings?: { __typename?: 'SigmaRailStockSummaryRatings', technicalRating?: number | null, setupQualityRating?: number | null, growthRating?: number | null, overallScore?: number | null } | null, valuation?: { __typename?: 'SigmaRailStockSummaryValuation', marketcap?: number | null, pe?: number | null, ps?: number | null } | null, growth?: { __typename?: 'SigmaRailStockSummaryGrowth', arqRevenueGrowthYoy?: number | null, arqEpsGrowthYoy?: number | null, aryRevenueYoyGrowth?: number | null, aryEpsGrowthYoy?: number | null } | null, restated?: { __typename?: 'SigmaRailStockSummaryRestated', mrtGrossmargin?: number | null, mrtNetmargin?: number | null, mrtRoe?: number | null, mrtRoic?: number | null, mrqDe?: number | null } | null, ownership?: { __typename?: 'SigmaRailStockSummaryOwnership', instShrholders?: number | null, instShrholdersQoqPct?: number | null, instCalendardate?: string | null } | null, quarters?: Array<{ __typename?: 'SigmaRailStockSummaryQuarter', reportperiod?: string | null, datekey?: string | null, revenueusd?: number | null, epsdilUsd?: number | null, grossmargin?: number | null, netmargin?: number | null }> | null, years?: Array<{ __typename?: 'SigmaRailStockSummaryYear', reportperiod?: string | null, datekey?: string | null, revenueusd?: number | null, epsdilUsd?: number | null }> | null, bars?: Array<{ __typename?: 'SigmaRailStockSummaryBar', date?: string | null, open?: number | null, high?: number | null, low?: number | null, close?: number | null, volume?: number | null, sma50d?: number | null, sma200d?: number | null, ema21d?: number | null, spyClose?: number | null }> | null } | null };

export type SigmaRailStockWholeHistoryQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  ticker: Scalars['String']['input'];
  asOfDate?: InputMaybe<Scalars['String']['input']>;
}>;


export type SigmaRailStockWholeHistoryQuery = { __typename?: 'Query', sigmarailStockSummary?: { __typename?: 'SigmaRailStockSummary', bars?: Array<{ __typename?: 'SigmaRailStockSummaryBar', date?: string | null, open?: number | null, high?: number | null, low?: number | null, close?: number | null, volume?: number | null, sma50d?: number | null, sma200d?: number | null, ema21d?: number | null, spyClose?: number | null }> | null } | null };

export type SigmaRailStockLinksQueryVariables = Exact<{
  tenantId: Scalars['ID']['input'];
  ticker: Scalars['String']['input'];
  asOfDate?: InputMaybe<Scalars['String']['input']>;
}>;


export type SigmaRailStockLinksQuery = { __typename?: 'Query', sigmarailStockSummary?: { __typename?: 'SigmaRailStockSummary', names?: { __typename?: 'SigmaRailStockSummaryNames', exchange?: string | null } | null, listing?: { __typename?: 'SigmaRailStockSummaryListing', isdelisted?: boolean | null, companysite?: string | null, secfilings?: string | null } | null } | null };

export const PageCursorsFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"pageCursorsFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"PageCursors"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"around"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"first"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"last"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"next"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"previous"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}}]}}]} as unknown as DocumentNode<PageCursorsFragmentFragment, unknown>;
export const CommonQueryCurrentUserFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryCurrentUserFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CurrentUserType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"email"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"language"}},{"kind":"Field","name":{"kind":"Name","value":"appearance"}},{"kind":"Field","name":{"kind":"Name","value":"themePreset"}},{"kind":"Field","name":{"kind":"Name","value":"roles"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"otpVerified"}},{"kind":"Field","name":{"kind":"Name","value":"otpEnabled"}}]}}]} as unknown as DocumentNode<CommonQueryCurrentUserFragmentFragment, unknown>;
export const CommonQueryMembershipFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryMembershipFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantMembershipType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}},{"kind":"Field","name":{"kind":"Name","value":"inviteeEmailAddress"}},{"kind":"Field","name":{"kind":"Name","value":"invitationToken"}},{"kind":"Field","name":{"kind":"Name","value":"userId"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}}]}}]} as unknown as DocumentNode<CommonQueryMembershipFragmentFragment, unknown>;
export const CommonQueryTenantItemFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryTenantItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"actionLoggingEnabled"}},{"kind":"Field","name":{"kind":"Name","value":"membership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"commonQueryMembershipFragment"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryMembershipFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantMembershipType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}},{"kind":"Field","name":{"kind":"Name","value":"inviteeEmailAddress"}},{"kind":"Field","name":{"kind":"Name","value":"invitationToken"}},{"kind":"Field","name":{"kind":"Name","value":"userId"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}}]}}]} as unknown as DocumentNode<CommonQueryTenantItemFragmentFragment, unknown>;
export const UseFavoriteDemoItem_ItemFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"useFavoriteDemoItem_item"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"ContentfulDemoItemFavoriteType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]}}]} as unknown as DocumentNode<UseFavoriteDemoItem_ItemFragment, unknown>;
export const DemoItemListItemFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"demoItemListItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"DemoItem"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"image"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"url"}}]}}]}}]} as unknown as DocumentNode<DemoItemListItemFragmentFragment, unknown>;
export const CrudDemoItemListItemFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"crudDemoItemListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CrudDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]} as unknown as DocumentNode<CrudDemoItemListItemFragment, unknown>;
export const DocumentListItemFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"documentListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"DocumentDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"file"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"url"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]} as unknown as DocumentNode<DocumentListItemFragment, unknown>;
export const StripePaymentIntentFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentIntentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentIntentType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}},{"kind":"Field","name":{"kind":"Name","value":"currency"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]} as unknown as DocumentNode<StripePaymentIntentFragmentFragment, unknown>;
export const StripePaymentMethodFragment_FragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}}]} as unknown as DocumentNode<StripePaymentMethodFragment_Fragment, unknown>;
export const SubscriptionActiveSubscriptionFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}}]} as unknown as DocumentNode<SubscriptionActiveSubscriptionFragmentFragment, unknown>;
export const SubscriptionPriceItemFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionPriceItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePriceType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}}]}}]} as unknown as DocumentNode<SubscriptionPriceItemFragmentFragment, unknown>;
export const SubscriptionActiveSubscriptionDetailsFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionDetailsFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionPriceItemFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionPriceItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePriceType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}}]} as unknown as DocumentNode<SubscriptionActiveSubscriptionDetailsFragmentFragment, unknown>;
export const StripeSetupIntentFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripeSetupIntentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripeSetupIntentType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}}]}}]} as unknown as DocumentNode<StripeSetupIntentFragmentFragment, unknown>;
export const StripePaymentMethodFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}}]} as unknown as DocumentNode<StripePaymentMethodFragmentFragment, unknown>;
export const SubscriptionPlanItemFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionPlanItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionPlanType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"amount"}}]}}]} as unknown as DocumentNode<SubscriptionPlanItemFragmentFragment, unknown>;
export const StripeChargeFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripeChargeFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripeChargeType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"created"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}},{"kind":"Field","name":{"kind":"Name","value":"paymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"invoice"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"plan"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionPlanItemFragment"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionPlanItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionPlanType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"amount"}}]}}]} as unknown as DocumentNode<StripeChargeFragmentFragment, unknown>;
export const NotificationsListItemFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsListItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"NotificationType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"data"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"readAt"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"issuer"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"email"}}]}}]}}]} as unknown as DocumentNode<NotificationsListItemFragmentFragment, unknown>;
export const NotificationsListContentFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsListContentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"Query"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasUnreadNotifications"}},{"kind":"Field","name":{"kind":"Name","value":"allNotifications"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"count"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"cursor"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"notificationsListItemFragment"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"endCursor"}},{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsListItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"NotificationType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"data"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"readAt"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"issuer"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"email"}}]}}]}}]} as unknown as DocumentNode<NotificationsListContentFragmentFragment, unknown>;
export const NotificationsButtonContentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsButtonContent"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"Query"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasUnreadNotifications"}},{"kind":"Field","name":{"kind":"Name","value":"unreadNotificationsCount"}}]}}]} as unknown as DocumentNode<NotificationsButtonContentFragment, unknown>;
export const TenantFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"tenantFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"slug"}},{"kind":"Field","name":{"kind":"Name","value":"actionLoggingEnabled"}},{"kind":"Field","name":{"kind":"Name","value":"membership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}}]}}]}}]} as unknown as DocumentNode<TenantFragmentFragment, unknown>;
export const ActionLogFragmentFragmentDoc = {"kind":"Document","definitions":[{"kind":"FragmentDefinition","name":{"kind":"Name","value":"actionLogFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"ActionLogType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"actionType"}},{"kind":"Field","name":{"kind":"Name","value":"entityType"}},{"kind":"Field","name":{"kind":"Name","value":"entityId"}},{"kind":"Field","name":{"kind":"Name","value":"entityName"}},{"kind":"Field","name":{"kind":"Name","value":"actorType"}},{"kind":"Field","name":{"kind":"Name","value":"actorEmail"}},{"kind":"Field","name":{"kind":"Name","value":"changes"}},{"kind":"Field","name":{"kind":"Name","value":"metadata"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]} as unknown as DocumentNode<ActionLogFragmentFragment, unknown>;
export const AiChatSubscriptionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"subscription","name":{"kind":"Name","value":"AiChatSubscription"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"conversationId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"aiChat"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"conversationId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"conversationId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"event"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"eventType"}},{"kind":"Field","name":{"kind":"Name","value":"message"}},{"kind":"Field","name":{"kind":"Name","value":"toolName"}},{"kind":"Field","name":{"kind":"Name","value":"toolDisplayName"}},{"kind":"Field","name":{"kind":"Name","value":"success"}},{"kind":"Field","name":{"kind":"Name","value":"hasData"}},{"kind":"Field","name":{"kind":"Name","value":"text"}},{"kind":"Field","name":{"kind":"Name","value":"toolsUsed"}},{"kind":"Field","name":{"kind":"Name","value":"conversationId"}}]}}]}}]}}]} as unknown as DocumentNode<AiChatSubscriptionSubscription, AiChatSubscriptionSubscriptionVariables>;
export const SendAiMessageOpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"SendAiMessageOp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"message"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"conversationId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"history"}},"type":{"kind":"ListType","type":{"kind":"NamedType","name":{"kind":"Name","value":"JSONString"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"sendAiMessage"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"message"},"value":{"kind":"Variable","name":{"kind":"Name","value":"message"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"conversationId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"conversationId"}}},{"kind":"Argument","name":{"kind":"Name","value":"history"},"value":{"kind":"Variable","name":{"kind":"Name","value":"history"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"error"}}]}}]}}]} as unknown as DocumentNode<SendAiMessageOpMutation, SendAiMessageOpMutationVariables>;
export const PagedPaginationListTestQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"pagedPaginationListTestQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"after"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"last"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"before"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allCrudDemoItems"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"after"}}},{"kind":"Argument","name":{"kind":"Name","value":"last"},"value":{"kind":"Variable","name":{"kind":"Name","value":"last"}}},{"kind":"Argument","name":{"kind":"Name","value":"before"},"value":{"kind":"Variable","name":{"kind":"Name","value":"before"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageCursors"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"around"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"first"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"last"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"next"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"previous"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}}]}}]}}]}}]} as unknown as DocumentNode<PagedPaginationListTestQueryQuery, PagedPaginationListTestQueryQueryVariables>;
export const PaginationListTestQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"paginationListTestQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"after"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"last"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"before"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allNotifications"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"after"}}},{"kind":"Argument","name":{"kind":"Name","value":"last"},"value":{"kind":"Variable","name":{"kind":"Name","value":"last"}}},{"kind":"Argument","name":{"kind":"Name","value":"before"},"value":{"kind":"Variable","name":{"kind":"Name","value":"before"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startCursor"}},{"kind":"Field","name":{"kind":"Name","value":"endCursor"}},{"kind":"Field","name":{"kind":"Name","value":"hasPreviousPage"}},{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}}]}}]}}]}}]} as unknown as DocumentNode<PaginationListTestQueryQuery, PaginationListTestQueryQueryVariables>;
export const CommonQueryCurrentUserQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"commonQueryCurrentUserQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"currentUser"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"commonQueryCurrentUserFragment"}},{"kind":"Field","name":{"kind":"Name","value":"tenants"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"commonQueryTenantItemFragment"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryMembershipFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantMembershipType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}},{"kind":"Field","name":{"kind":"Name","value":"inviteeEmailAddress"}},{"kind":"Field","name":{"kind":"Name","value":"invitationToken"}},{"kind":"Field","name":{"kind":"Name","value":"userId"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryCurrentUserFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CurrentUserType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"email"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"language"}},{"kind":"Field","name":{"kind":"Name","value":"appearance"}},{"kind":"Field","name":{"kind":"Name","value":"themePreset"}},{"kind":"Field","name":{"kind":"Name","value":"roles"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"otpVerified"}},{"kind":"Field","name":{"kind":"Name","value":"otpEnabled"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryTenantItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"actionLoggingEnabled"}},{"kind":"Field","name":{"kind":"Name","value":"membership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"commonQueryMembershipFragment"}}]}}]}}]} as unknown as DocumentNode<CommonQueryCurrentUserQueryQuery, CommonQueryCurrentUserQueryQueryVariables>;
export const BackupConfigQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"backupConfigQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"backupConfig"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"enabled"}},{"kind":"Field","name":{"kind":"Name","value":"backupIntervalHours"}},{"kind":"Field","name":{"kind":"Name","value":"retentionDays"}},{"kind":"Field","name":{"kind":"Name","value":"emailRecipients"}},{"kind":"Field","name":{"kind":"Name","value":"selectedModules"}},{"kind":"Field","name":{"kind":"Name","value":"selectedModels"}},{"kind":"Field","name":{"kind":"Name","value":"excludedModels"}}]}}]}}]} as unknown as DocumentNode<BackupConfigQueryQuery, BackupConfigQueryQueryVariables>;
export const AvailableBackupModulesQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"availableBackupModulesQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"availableBackupModules"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"modelCount"}}]}}]}}]} as unknown as DocumentNode<AvailableBackupModulesQueryQuery, AvailableBackupModulesQueryQueryVariables>;
export const AvailableBackupModelsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"availableBackupModelsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"moduleId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"availableBackupModels"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"moduleId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"moduleId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"appLabel"}},{"kind":"Field","name":{"kind":"Name","value":"modelName"}},{"kind":"Field","name":{"kind":"Name","value":"displayName"}},{"kind":"Field","name":{"kind":"Name","value":"fullName"}}]}}]}}]} as unknown as DocumentNode<AvailableBackupModelsQueryQuery, AvailableBackupModelsQueryQueryVariables>;
export const BackupRecordsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"backupRecordsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"after"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"backupRecords"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"after"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"filePath"}},{"kind":"Field","name":{"kind":"Name","value":"fileSize"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"errorMessage"}},{"kind":"Field","name":{"kind":"Name","value":"modelCounts"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"downloadUrl"}},{"kind":"Field","name":{"kind":"Name","value":"isEncrypted"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}},{"kind":"Field","name":{"kind":"Name","value":"endCursor"}}]}}]}}]}}]} as unknown as DocumentNode<BackupRecordsQueryQuery, BackupRecordsQueryQueryVariables>;
export const UpdateBackupConfigMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"updateBackupConfigMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"BackupConfigInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateBackupConfig"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"backupConfig"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"enabled"}},{"kind":"Field","name":{"kind":"Name","value":"backupIntervalHours"}},{"kind":"Field","name":{"kind":"Name","value":"retentionDays"}},{"kind":"Field","name":{"kind":"Name","value":"emailRecipients"}},{"kind":"Field","name":{"kind":"Name","value":"selectedModules"}},{"kind":"Field","name":{"kind":"Name","value":"selectedModels"}},{"kind":"Field","name":{"kind":"Name","value":"excludedModels"}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"error"}}]}}]}}]} as unknown as DocumentNode<UpdateBackupConfigMutationMutation, UpdateBackupConfigMutationMutationVariables>;
export const DeleteBackupMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"deleteBackupMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"backupId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteBackup"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"backupId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"backupId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"error"}}]}}]}}]} as unknown as DocumentNode<DeleteBackupMutationMutation, DeleteBackupMutationMutationVariables>;
export const TriggerBackupMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"triggerBackupMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"triggerBackup"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"error"}},{"kind":"Field","name":{"kind":"Name","value":"backupId"}}]}}]}}]} as unknown as DocumentNode<TriggerBackupMutationMutation, TriggerBackupMutationMutationVariables>;
export const DownloadBackupDecryptedMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"downloadBackupDecryptedMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"backupId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"downloadBackupDecrypted"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"backupId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"backupId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"content"}},{"kind":"Field","name":{"kind":"Name","value":"error"}}]}}]}}]} as unknown as DocumentNode<DownloadBackupDecryptedMutationMutation, DownloadBackupDecryptedMutationMutationVariables>;
export const RestoreBackupMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"restoreBackupMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"backupId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"conflictStrategy"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ConflictStrategyEnum"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"restoreBackup"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"backupId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"backupId"}}},{"kind":"Argument","name":{"kind":"Name","value":"conflictStrategy"},"value":{"kind":"Variable","name":{"kind":"Name","value":"conflictStrategy"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"error"}},{"kind":"Field","name":{"kind":"Name","value":"restoreId"}}]}}]}}]} as unknown as DocumentNode<RestoreBackupMutationMutation, RestoreBackupMutationMutationVariables>;
export const BackupEligibleRecipientsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"backupEligibleRecipientsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"backupEligibleRecipients"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"userId"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}}]}}]}}]} as unknown as DocumentNode<BackupEligibleRecipientsQueryQuery, BackupEligibleRecipientsQueryQueryVariables>;
export const RestoreRecordsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"restoreRecordsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"after"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"restoreRecords"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"after"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"conflictStrategy"}},{"kind":"Field","name":{"kind":"Name","value":"modelCounts"}},{"kind":"Field","name":{"kind":"Name","value":"errorMessage"}},{"kind":"Field","name":{"kind":"Name","value":"startedAt"}},{"kind":"Field","name":{"kind":"Name","value":"completedAt"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"totalCreated"}},{"kind":"Field","name":{"kind":"Name","value":"totalUpdated"}},{"kind":"Field","name":{"kind":"Name","value":"totalSkipped"}},{"kind":"Field","name":{"kind":"Name","value":"totalFailed"}},{"kind":"Field","name":{"kind":"Name","value":"backupRecord"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}},{"kind":"Field","name":{"kind":"Name","value":"endCursor"}}]}}]}}]}}]} as unknown as DocumentNode<RestoreRecordsQueryQuery, RestoreRecordsQueryQueryVariables>;
export const ConfigContentfulAppConfigQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"configContentfulAppConfigQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"appConfigCollection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"limit"},"value":{"kind":"IntValue","value":"1"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"items"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"privacyPolicy"}},{"kind":"Field","name":{"kind":"Name","value":"termsAndConditions"}}]}}]}}]}}]} as unknown as DocumentNode<ConfigContentfulAppConfigQueryQuery, ConfigContentfulAppConfigQueryQueryVariables>;
export const UseFavoriteDemoItemListCreateMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"useFavoriteDemoItemListCreateMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateFavoriteContentfulDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createFavoriteContentfulDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"contentfulDemoItemFavoriteEdge"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]}}]}}]}}]}}]} as unknown as DocumentNode<UseFavoriteDemoItemListCreateMutationMutation, UseFavoriteDemoItemListCreateMutationMutationVariables>;
export const UseFavoriteDemoItemListDeleteMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"useFavoriteDemoItemListDeleteMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteFavoriteContentfulDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteFavoriteContentfulDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<UseFavoriteDemoItemListDeleteMutationMutation, UseFavoriteDemoItemListDeleteMutationMutationVariables>;
export const UseFavoriteDemoItemListQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"useFavoriteDemoItemListQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allContentfulDemoItemFavorites"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"100"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"useFavoriteDemoItem_item"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"useFavoriteDemoItem_item"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"ContentfulDemoItemFavoriteType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]}}]} as unknown as DocumentNode<UseFavoriteDemoItemListQueryQuery, UseFavoriteDemoItemListQueryQueryVariables>;
export const DemoItemQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"demoItemQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"demoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"image"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"url"}},{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"description"}}]}}]}}]}}]} as unknown as DocumentNode<DemoItemQueryQuery, DemoItemQueryQueryVariables>;
export const DemoItemsAllQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"demoItemsAllQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"demoItemCollection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"items"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"sys"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"demoItemListItemFragment"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"demoItemListItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"DemoItem"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"image"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"url"}}]}}]}}]} as unknown as DocumentNode<DemoItemsAllQueryQuery, DemoItemsAllQueryQueryVariables>;
export const AddCrudDemoItemMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"addCrudDemoItemMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateCrudDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createCrudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"crudDemoItemEdge"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]}}]}}]} as unknown as DocumentNode<AddCrudDemoItemMutationMutation, AddCrudDemoItemMutationMutationVariables>;
export const CrudDemoItemDetailsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"crudDemoItemDetailsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"crudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]} as unknown as DocumentNode<CrudDemoItemDetailsQueryQuery, CrudDemoItemDetailsQueryQueryVariables>;
export const CrudDemoItemListQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"CrudDemoItemListQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"after"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"last"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"before"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allCrudDemoItems"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"after"}}},{"kind":"Argument","name":{"kind":"Name","value":"last"},"value":{"kind":"Variable","name":{"kind":"Name","value":"last"}}},{"kind":"Argument","name":{"kind":"Name","value":"before"},"value":{"kind":"Variable","name":{"kind":"Name","value":"before"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"crudDemoItemListItem"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageCursors"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"pageCursorsFragment"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"crudDemoItemListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CrudDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"pageCursorsFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"PageCursors"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"around"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"first"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"last"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"next"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}},{"kind":"Field","name":{"kind":"Name","value":"previous"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cursor"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"page"}}]}}]}}]} as unknown as DocumentNode<CrudDemoItemListQueryQuery, CrudDemoItemListQueryQueryVariables>;
export const CrudDemoItemListItemTestQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"crudDemoItemListItemTestQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","alias":{"kind":"Name","value":"item"},"name":{"kind":"Name","value":"crudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"StringValue","value":"test-id","block":false}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"crudDemoItemListItem"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"crudDemoItemListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CrudDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]} as unknown as DocumentNode<CrudDemoItemListItemTestQueryQuery, CrudDemoItemListItemTestQueryQueryVariables>;
export const CrudDemoItemListItemDeleteMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"crudDemoItemListItemDeleteMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteCrudDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteCrudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<CrudDemoItemListItemDeleteMutationMutation, CrudDemoItemListItemDeleteMutationMutationVariables>;
export const CrudDemoItemListItemDefaultStoryQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"crudDemoItemListItemDefaultStoryQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","alias":{"kind":"Name","value":"item"},"name":{"kind":"Name","value":"crudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"StringValue","value":"test-id","block":false}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"crudDemoItemListItem"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"crudDemoItemListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CrudDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]} as unknown as DocumentNode<CrudDemoItemListItemDefaultStoryQueryQuery, CrudDemoItemListItemDefaultStoryQueryQueryVariables>;
export const EditCrudDemoItemQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"editCrudDemoItemQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"crudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]} as unknown as DocumentNode<EditCrudDemoItemQueryQuery, EditCrudDemoItemQueryQueryVariables>;
export const EditCrudDemoItemContentMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"editCrudDemoItemContentMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateCrudDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateCrudDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"crudDemoItem"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]}}]} as unknown as DocumentNode<EditCrudDemoItemContentMutationMutation, EditCrudDemoItemContentMutationMutationVariables>;
export const DocumentsListQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"documentsListQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allDocumentDemoItems"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"10"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"documentListItem"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"documentListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"DocumentDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"file"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"url"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]} as unknown as DocumentNode<DocumentsListQueryQuery, DocumentsListQueryQueryVariables>;
export const DocumentsListCreateMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"documentsListCreateMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateDocumentDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createDocumentDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"documentDemoItemEdge"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"documentListItem"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"documentListItem"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"DocumentDemoItemType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"file"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"url"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]} as unknown as DocumentNode<DocumentsListCreateMutationMutation, DocumentsListCreateMutationMutationVariables>;
export const DocumentsDeleteMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"documentsDeleteMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteDocumentDemoItemMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteDocumentDemoItem"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<DocumentsDeleteMutationMutation, DocumentsDeleteMutationMutationVariables>;
export const StripeCreatePaymentIntentMutation_Document = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"stripeCreatePaymentIntentMutation_"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreatePaymentIntentMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createPaymentIntent"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"paymentIntent"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentIntentFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}},{"kind":"Field","name":{"kind":"Name","value":"currency"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentIntentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentIntentType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}},{"kind":"Field","name":{"kind":"Name","value":"currency"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]} as unknown as DocumentNode<StripeCreatePaymentIntentMutation_Mutation, StripeCreatePaymentIntentMutation_MutationVariables>;
export const StripeUpdatePaymentIntentMutation_Document = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"stripeUpdatePaymentIntentMutation_"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdatePaymentIntentMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updatePaymentIntent"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"paymentIntent"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentIntentFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}},{"kind":"Field","name":{"kind":"Name","value":"currency"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentIntentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentIntentType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}},{"kind":"Field","name":{"kind":"Name","value":"currency"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}}]}}]} as unknown as DocumentNode<StripeUpdatePaymentIntentMutation_Mutation, StripeUpdatePaymentIntentMutation_MutationVariables>;
export const StripeSubscriptionQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"stripeSubscriptionQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allPaymentMethods"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"100"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment"}},{"kind":"Field","name":{"kind":"Name","value":"__typename"}}]}},{"kind":"Field","name":{"kind":"Name","value":"cursor"}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"endCursor"}},{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"activeSubscription"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"__typename"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]} as unknown as DocumentNode<StripeSubscriptionQueryQuery, StripeSubscriptionQueryQueryVariables>;
export const StripeDeletePaymentMethodMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"stripeDeletePaymentMethodMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeletePaymentMethodMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletePaymentMethod"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}},{"kind":"Field","name":{"kind":"Name","value":"activeSubscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}}]} as unknown as DocumentNode<StripeDeletePaymentMethodMutationMutation, StripeDeletePaymentMethodMutationMutationVariables>;
export const StripeUpdateDefaultPaymentMethodMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"stripeUpdateDefaultPaymentMethodMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateDefaultPaymentMethodMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateDefaultPaymentMethod"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"activeSubscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"paymentMethodEdge"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}}]} as unknown as DocumentNode<StripeUpdateDefaultPaymentMethodMutationMutation, StripeUpdateDefaultPaymentMethodMutationMutationVariables>;
export const SubscriptionActivePlanDetailsQuery_Document = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"subscriptionActivePlanDetailsQuery_"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"activeSubscription"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]} as unknown as DocumentNode<SubscriptionActivePlanDetailsQuery_Query, SubscriptionActivePlanDetailsQuery_QueryVariables>;
export const SubscriptionCancelActiveSubscriptionMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"subscriptionCancelActiveSubscriptionMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CancelActiveSubscriptionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"cancelActiveSubscription"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"subscriptionSchedule"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]} as unknown as DocumentNode<SubscriptionCancelActiveSubscriptionMutationMutation, SubscriptionCancelActiveSubscriptionMutationMutationVariables>;
export const StripeCreateSetupIntentMutation_Document = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"stripeCreateSetupIntentMutation_"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateSetupIntentMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createSetupIntent"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"setupIntent"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripeSetupIntentFragment"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripeSetupIntentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripeSetupIntentType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"clientSecret"}}]}}]} as unknown as DocumentNode<StripeCreateSetupIntentMutation_Mutation, StripeCreateSetupIntentMutation_MutationVariables>;
export const SubscriptionChangeActiveSubscriptionMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"subscriptionChangeActiveSubscriptionMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ChangeActiveSubscriptionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"changeActiveSubscription"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"subscriptionSchedule"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment_"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionActiveSubscriptionFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionScheduleType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"phases"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"endDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"item"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quantity"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"startDate"}},{"kind":"Field","name":{"kind":"Name","value":"trialEnd"}},{"kind":"Field","name":{"kind":"Name","value":"trialStart"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"canActivateTrial"}},{"kind":"Field","name":{"kind":"Name","value":"defaultPaymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment_"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]} as unknown as DocumentNode<SubscriptionChangeActiveSubscriptionMutationMutation, SubscriptionChangeActiveSubscriptionMutationMutationVariables>;
export const SubscriptionPlansAllQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"subscriptionPlansAllQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allSubscriptionPlans"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"100"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionPriceItemFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionPriceItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePriceType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"unitAmount"}}]}}]} as unknown as DocumentNode<SubscriptionPlansAllQueryQuery, SubscriptionPlansAllQueryQueryVariables>;
export const StripeAllChargesQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"stripeAllChargesQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allCharges"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripeChargeFragment"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripePaymentMethodFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripePaymentMethodType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"card"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"subscriptionPlanItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"SubscriptionPlanType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"pk"}},{"kind":"Field","name":{"kind":"Name","value":"product"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}},{"kind":"Field","name":{"kind":"Name","value":"amount"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"stripeChargeFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"StripeChargeType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"created"}},{"kind":"Field","name":{"kind":"Name","value":"billingDetails"}},{"kind":"Field","name":{"kind":"Name","value":"paymentMethod"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"stripePaymentMethodFragment"}},{"kind":"Field","name":{"kind":"Name","value":"id"}}]}},{"kind":"Field","name":{"kind":"Name","value":"amount"}},{"kind":"Field","name":{"kind":"Name","value":"invoice"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"subscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"plan"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"subscriptionPlanItemFragment"}}]}}]}}]}}]}}]} as unknown as DocumentNode<StripeAllChargesQueryQuery, StripeAllChargesQueryQueryVariables>;
export const GenerateSaasIdeasMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"generateSaasIdeasMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"GenerateSaasIdeasMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"generateSaasIdeas"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"response"}}]}}]}}]} as unknown as DocumentNode<GenerateSaasIdeasMutationMutation, GenerateSaasIdeasMutationMutationVariables>;
export const NotificationMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"notificationMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateNotificationMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateNotification"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasUnreadNotifications"}},{"kind":"Field","name":{"kind":"Name","value":"unreadNotificationsCount"}},{"kind":"Field","name":{"kind":"Name","value":"notificationEdge"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"readAt"}}]}}]}}]}}]}}]} as unknown as DocumentNode<NotificationMutationMutation, NotificationMutationMutationVariables>;
export const NotificationsListQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"notificationsListQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"count"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}},"defaultValue":{"kind":"IntValue","value":"20"}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"cursor"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"notificationsListContentFragment"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"notificationsButtonContent"}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsListItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"NotificationType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"data"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"readAt"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"issuer"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"email"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsListContentFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"Query"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasUnreadNotifications"}},{"kind":"Field","name":{"kind":"Name","value":"allNotifications"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"count"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"cursor"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"FragmentSpread","name":{"kind":"Name","value":"notificationsListItemFragment"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"endCursor"}},{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsButtonContent"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"Query"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasUnreadNotifications"}},{"kind":"Field","name":{"kind":"Name","value":"unreadNotificationsCount"}}]}}]} as unknown as DocumentNode<NotificationsListQueryQuery, NotificationsListQueryQueryVariables>;
export const NotificationCreatedSubscriptionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"subscription","name":{"kind":"Name","value":"NotificationCreatedSubscription"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"notificationCreated"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"notification"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"notificationsListItemFragment"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"notificationsListItemFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"NotificationType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"data"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"readAt"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"issuer"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"email"}}]}}]}}]} as unknown as DocumentNode<NotificationCreatedSubscriptionSubscription, NotificationCreatedSubscriptionSubscriptionVariables>;
export const NotificationsListMarkAsReadMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"notificationsListMarkAsReadMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"MarkReadAllNotificationsMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"markReadAllNotifications"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"hasUnreadNotifications"}},{"kind":"Field","name":{"kind":"Name","value":"unreadNotificationsCount"}}]}}]}}]} as unknown as DocumentNode<NotificationsListMarkAsReadMutationMutation, NotificationsListMarkAsReadMutationMutationVariables>;
export const PasskeysQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"PasskeysQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"myPasskeys"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"20"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"authenticatorType"}},{"kind":"Field","name":{"kind":"Name","value":"transports"}},{"kind":"Field","name":{"kind":"Name","value":"isActive"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedAt"}},{"kind":"Field","name":{"kind":"Name","value":"useCount"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}}]}}]} as unknown as DocumentNode<PasskeysQueryQuery, PasskeysQueryQueryVariables>;
export const RenameUserPasskeyDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"RenameUserPasskey"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"name"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"renamePasskey"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"name"},"value":{"kind":"Variable","name":{"kind":"Name","value":"name"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"passkey"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]}}]} as unknown as DocumentNode<RenameUserPasskeyMutation, RenameUserPasskeyMutationVariables>;
export const DeletePasskeyDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"DeletePasskey"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeletePasskeyMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletePasskey"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<DeletePasskeyMutation, DeletePasskeyMutationVariables>;
export const ScimTokensQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SCIMTokensQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"scimTokens"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"tokenPrefix"}},{"kind":"Field","name":{"kind":"Name","value":"isActive"}},{"kind":"Field","name":{"kind":"Name","value":"expiresAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedIp"}},{"kind":"Field","name":{"kind":"Name","value":"requestCount"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}}]}}]} as unknown as DocumentNode<ScimTokensQueryQuery, ScimTokensQueryQueryVariables>;
export const CreateScimTokenDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"CreateSCIMToken"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateSCIMTokenMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createScimToken"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"scimToken"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"tokenPrefix"}}]}},{"kind":"Field","name":{"kind":"Name","value":"rawToken"}}]}}]}}]} as unknown as DocumentNode<CreateScimTokenMutation, CreateScimTokenMutationVariables>;
export const RevokeScimTokenOpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"RevokeSCIMTokenOp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"revokeScimToken"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<RevokeScimTokenOpMutation, RevokeScimTokenOpMutationVariables>;
export const SsoConnectionsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SSOConnectionsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnections"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"allowedDomains"}},{"kind":"Field","name":{"kind":"Name","value":"jitProvisioningEnabled"}},{"kind":"Field","name":{"kind":"Name","value":"samlEntityId"}},{"kind":"Field","name":{"kind":"Name","value":"samlSsoUrl"}},{"kind":"Field","name":{"kind":"Name","value":"oidcIssuer"}},{"kind":"Field","name":{"kind":"Name","value":"oidcClientId"}},{"kind":"Field","name":{"kind":"Name","value":"lastLoginAt"}},{"kind":"Field","name":{"kind":"Name","value":"loginCount"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"spMetadataUrl"}}]}}]}}]}}]}}]} as unknown as DocumentNode<SsoConnectionsQueryQuery, SsoConnectionsQueryQueryVariables>;
export const CreateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"CreateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}}]}}]}}]} as unknown as DocumentNode<CreateSsoConnectionMutation, CreateSsoConnectionMutationVariables>;
export const UpdateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"UpdateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}}]}}]}}]} as unknown as DocumentNode<UpdateSsoConnectionMutation, UpdateSsoConnectionMutationVariables>;
export const ActivateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"ActivateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ActivateSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"activateSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}}]}}]}}]} as unknown as DocumentNode<ActivateSsoConnectionMutation, ActivateSsoConnectionMutationVariables>;
export const DeactivateSsoConnectionOpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"DeactivateSSOConnectionOp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deactivateSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}}]}}]}}]} as unknown as DocumentNode<DeactivateSsoConnectionOpMutation, DeactivateSsoConnectionOpMutationVariables>;
export const DeleteSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"DeleteSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<DeleteSsoConnectionMutation, DeleteSsoConnectionMutationVariables>;
export const SessionsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SessionsQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"mySessions"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"sessionId"}},{"kind":"Field","name":{"kind":"Name","value":"deviceName"}},{"kind":"Field","name":{"kind":"Name","value":"deviceType"}},{"kind":"Field","name":{"kind":"Name","value":"browser"}},{"kind":"Field","name":{"kind":"Name","value":"operatingSystem"}},{"kind":"Field","name":{"kind":"Name","value":"ipAddress"}},{"kind":"Field","name":{"kind":"Name","value":"location"}},{"kind":"Field","name":{"kind":"Name","value":"isActive"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"lastActivityAt"}},{"kind":"Field","name":{"kind":"Name","value":"expiresAt"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}}]}}]} as unknown as DocumentNode<SessionsQueryQuery, SessionsQueryQueryVariables>;
export const RevokeSessionOpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"RevokeSessionOp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"sessionId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"reason"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"revokeSession"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"sessionId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"sessionId"}}},{"kind":"Argument","name":{"kind":"Name","value":"reason"},"value":{"kind":"Variable","name":{"kind":"Name","value":"reason"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<RevokeSessionOpMutation, RevokeSessionOpMutationVariables>;
export const RevokeAllSessionsOpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"RevokeAllSessionsOp"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"revokeAllSessions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"revokedCount"}}]}}]}}]} as unknown as DocumentNode<RevokeAllSessionsOpMutation, RevokeAllSessionsOpMutationVariables>;
export const DeleteTenantMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"deleteTenantMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteTenantMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteTenant"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}},{"kind":"Field","name":{"kind":"Name","value":"clientMutationId"}}]}}]}}]} as unknown as DocumentNode<DeleteTenantMutationMutation, DeleteTenantMutationMutationVariables>;
export const UpdateTenantMembershipMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"updateTenantMembershipMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateTenantMembershipMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateTenantMembership"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenantMembership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"commonQueryMembershipFragment"}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryMembershipFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantMembershipType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}},{"kind":"Field","name":{"kind":"Name","value":"inviteeEmailAddress"}},{"kind":"Field","name":{"kind":"Name","value":"invitationToken"}},{"kind":"Field","name":{"kind":"Name","value":"userId"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}}]}}]} as unknown as DocumentNode<UpdateTenantMembershipMutationMutation, UpdateTenantMembershipMutationMutationVariables>;
export const DeleteTenantMembershipMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"deleteTenantMembershipMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteTenantMembershipMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteTenantMembership"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}},{"kind":"Field","name":{"kind":"Name","value":"clientMutationId"}}]}}]}}]} as unknown as DocumentNode<DeleteTenantMembershipMutationMutation, DeleteTenantMembershipMutationMutationVariables>;
export const ResendTenantInvitationMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"resendTenantInvitationMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ResendTenantInvitationMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"resendTenantInvitation"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<ResendTenantInvitationMutationMutation, ResendTenantInvitationMutationMutationVariables>;
export const TenantMembersListQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"tenantMembersListQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenant"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"userMemberships"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}},{"kind":"Field","name":{"kind":"Name","value":"inviteeEmailAddress"}},{"kind":"Field","name":{"kind":"Name","value":"userId"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"organizationRoles"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"color"}},{"kind":"Field","name":{"kind":"Name","value":"isSystemRole"}},{"kind":"Field","name":{"kind":"Name","value":"isOwnerRole"}}]}}]}}]}}]}}]} as unknown as DocumentNode<TenantMembersListQueryQuery, TenantMembersListQueryQueryVariables>;
export const SsoDiscoverDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SSODiscover"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"email"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoDiscover"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"email"},"value":{"kind":"Variable","name":{"kind":"Name","value":"email"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoAvailable"}},{"kind":"Field","name":{"kind":"Name","value":"requireSso"}},{"kind":"Field","name":{"kind":"Name","value":"connections"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"tenantId"}},{"kind":"Field","name":{"kind":"Name","value":"tenantName"}},{"kind":"Field","name":{"kind":"Name","value":"loginUrl"}}]}}]}}]}}]} as unknown as DocumentNode<SsoDiscoverQuery, SsoDiscoverQueryVariables>;
export const TenantAuditLogsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"TenantAuditLogsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"eventType"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"userEmail"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"success"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Boolean"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"startDate"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"endDate"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"search"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoAuditLogs"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"eventType"},"value":{"kind":"Variable","name":{"kind":"Name","value":"eventType"}}},{"kind":"Argument","name":{"kind":"Name","value":"userEmail"},"value":{"kind":"Variable","name":{"kind":"Name","value":"userEmail"}}},{"kind":"Argument","name":{"kind":"Name","value":"success"},"value":{"kind":"Variable","name":{"kind":"Name","value":"success"}}},{"kind":"Argument","name":{"kind":"Name","value":"startDate"},"value":{"kind":"Variable","name":{"kind":"Name","value":"startDate"}}},{"kind":"Argument","name":{"kind":"Name","value":"endDate"},"value":{"kind":"Variable","name":{"kind":"Name","value":"endDate"}}},{"kind":"Argument","name":{"kind":"Name","value":"search"},"value":{"kind":"Variable","name":{"kind":"Name","value":"search"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"eventType"}},{"kind":"Field","name":{"kind":"Name","value":"eventDescription"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"connectionName"}},{"kind":"Field","name":{"kind":"Name","value":"ipAddress"}},{"kind":"Field","name":{"kind":"Name","value":"success"}},{"kind":"Field","name":{"kind":"Name","value":"errorMessage"}},{"kind":"Field","name":{"kind":"Name","value":"metadata"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}},{"kind":"Field","name":{"kind":"Name","value":"hasPreviousPage"}},{"kind":"Field","name":{"kind":"Name","value":"startCursor"}},{"kind":"Field","name":{"kind":"Name","value":"endCursor"}}]}}]}}]}}]} as unknown as DocumentNode<TenantAuditLogsQueryQuery, TenantAuditLogsQueryQueryVariables>;
export const TenantPasskeysQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"TenantPasskeysQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"search"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenantPasskeys"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"search"},"value":{"kind":"Variable","name":{"kind":"Name","value":"search"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"authenticatorType"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedAt"}},{"kind":"Field","name":{"kind":"Name","value":"useCount"}},{"kind":"Field","name":{"kind":"Name","value":"userEmail"}},{"kind":"Field","name":{"kind":"Name","value":"userName"}}]}}]}}]} as unknown as DocumentNode<TenantPasskeysQueryQuery, TenantPasskeysQueryQueryVariables>;
export const MyPasskeysQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"MyPasskeysQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"myPasskeys"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"authenticatorType"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedAt"}},{"kind":"Field","name":{"kind":"Name","value":"useCount"}}]}}]}}]}}]}}]} as unknown as DocumentNode<MyPasskeysQueryQuery, MyPasskeysQueryQueryVariables>;
export const TenantSecurityDeletePasskeyDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityDeletePasskey"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeletePasskeyMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletePasskey"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<TenantSecurityDeletePasskeyMutation, TenantSecurityDeletePasskeyMutationVariables>;
export const TenantSecurityDeleteTenantPasskeyDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityDeleteTenantPasskey"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteTenantPasskey"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<TenantSecurityDeleteTenantPasskeyMutation, TenantSecurityDeleteTenantPasskeyMutationVariables>;
export const TenantScimTokensQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"TenantSCIMTokensQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"scimTokens"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"tokenPrefix"}},{"kind":"Field","name":{"kind":"Name","value":"isActive"}},{"kind":"Field","name":{"kind":"Name","value":"expiresAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedIp"}},{"kind":"Field","name":{"kind":"Name","value":"requestCount"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}}]}}]} as unknown as DocumentNode<TenantScimTokensQueryQuery, TenantScimTokensQueryQueryVariables>;
export const TenantSecurityCreateScimTokenDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityCreateSCIMToken"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateSCIMTokenMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createScimToken"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"scimToken"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"tokenPrefix"}}]}},{"kind":"Field","name":{"kind":"Name","value":"rawToken"}}]}}]}}]} as unknown as DocumentNode<TenantSecurityCreateScimTokenMutation, TenantSecurityCreateScimTokenMutationVariables>;
export const TenantSecurityRevokeScimTokenDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityRevokeSCIMToken"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"revokeScimToken"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<TenantSecurityRevokeScimTokenMutation, TenantSecurityRevokeScimTokenMutationVariables>;
export const TenantSecuritySsoConnectionsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"TenantSecuritySSOConnectionsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnections"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"allowedDomains"}},{"kind":"Field","name":{"kind":"Name","value":"enforceSso"}},{"kind":"Field","name":{"kind":"Name","value":"jitProvisioningEnabled"}},{"kind":"Field","name":{"kind":"Name","value":"samlEntityId"}},{"kind":"Field","name":{"kind":"Name","value":"samlSsoUrl"}},{"kind":"Field","name":{"kind":"Name","value":"oidcIssuer"}},{"kind":"Field","name":{"kind":"Name","value":"oidcClientId"}},{"kind":"Field","name":{"kind":"Name","value":"lastLoginAt"}},{"kind":"Field","name":{"kind":"Name","value":"loginCount"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"spMetadataUrl"}},{"kind":"Field","name":{"kind":"Name","value":"spAcsUrl"}},{"kind":"Field","name":{"kind":"Name","value":"spEntityId"}},{"kind":"Field","name":{"kind":"Name","value":"oidcCallbackUrl"}},{"kind":"Field","name":{"kind":"Name","value":"oidcLoginUrl"}}]}}]}}]}}]}}]} as unknown as DocumentNode<TenantSecuritySsoConnectionsQueryQuery, TenantSecuritySsoConnectionsQueryQueryVariables>;
export const TenantSecurityCreateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityCreateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"spMetadataUrl"}},{"kind":"Field","name":{"kind":"Name","value":"spAcsUrl"}},{"kind":"Field","name":{"kind":"Name","value":"spEntityId"}},{"kind":"Field","name":{"kind":"Name","value":"oidcCallbackUrl"}},{"kind":"Field","name":{"kind":"Name","value":"oidcLoginUrl"}}]}}]}}]}}]} as unknown as DocumentNode<TenantSecurityCreateSsoConnectionMutation, TenantSecurityCreateSsoConnectionMutationVariables>;
export const TenantSecurityDeleteSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityDeleteSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeleteSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deletedIds"}}]}}]}}]} as unknown as DocumentNode<TenantSecurityDeleteSsoConnectionMutation, TenantSecurityDeleteSsoConnectionMutationVariables>;
export const TenantSecurityActivateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityActivateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ActivateSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"activateSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}}]}}]}}]} as unknown as DocumentNode<TenantSecurityActivateSsoConnectionMutation, TenantSecurityActivateSsoConnectionMutationVariables>;
export const TenantSecurityDeactivateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityDeactivateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deactivateSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}}]}}]}}]} as unknown as DocumentNode<TenantSecurityDeactivateSsoConnectionMutation, TenantSecurityDeactivateSsoConnectionMutationVariables>;
export const TenantSecurityUpdateSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityUpdateSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateSSOConnectionMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ssoConnection"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"enforceSso"}},{"kind":"Field","name":{"kind":"Name","value":"spMetadataUrl"}},{"kind":"Field","name":{"kind":"Name","value":"spAcsUrl"}},{"kind":"Field","name":{"kind":"Name","value":"spEntityId"}},{"kind":"Field","name":{"kind":"Name","value":"oidcCallbackUrl"}}]}}]}}]}}]} as unknown as DocumentNode<TenantSecurityUpdateSsoConnectionMutation, TenantSecurityUpdateSsoConnectionMutationVariables>;
export const TenantSecurityTestSsoConnectionDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"TenantSecurityTestSSOConnection"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"testSsoConnection"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"result"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"connectionId"}},{"kind":"Field","name":{"kind":"Name","value":"connectionName"}},{"kind":"Field","name":{"kind":"Name","value":"connectionType"}},{"kind":"Field","name":{"kind":"Name","value":"overallStatus"}},{"kind":"Field","name":{"kind":"Name","value":"testedAt"}},{"kind":"Field","name":{"kind":"Name","value":"checks"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"status"}},{"kind":"Field","name":{"kind":"Name","value":"message"}},{"kind":"Field","name":{"kind":"Name","value":"details"}}]}}]}}]}}]}}]} as unknown as DocumentNode<TenantSecurityTestSsoConnectionMutation, TenantSecurityTestSsoConnectionMutationVariables>;
export const CurrentTenantQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"currentTenantQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenant"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"tenantFragment"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"tenantFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"TenantType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"slug"}},{"kind":"Field","name":{"kind":"Name","value":"actionLoggingEnabled"}},{"kind":"Field","name":{"kind":"Name","value":"membership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}}]}}]}}]} as unknown as DocumentNode<CurrentTenantQueryQuery, CurrentTenantQueryQueryVariables>;
export const AddTenantMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"addTenantMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateTenantMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createTenant"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenantEdge"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]}}]}}]} as unknown as DocumentNode<AddTenantMutationMutation, AddTenantMutationMutationVariables>;
export const AcceptTenantInvitationMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"acceptTenantInvitationMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"AcceptTenantInvitationMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"acceptTenantInvitation"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<AcceptTenantInvitationMutationMutation, AcceptTenantInvitationMutationMutationVariables>;
export const DeclineTenantInvitationMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"declineTenantInvitationMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DeclineTenantInvitationMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"declineTenantInvitation"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<DeclineTenantInvitationMutationMutation, DeclineTenantInvitationMutationMutationVariables>;
export const AllActionLogsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"allActionLogsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"first"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Int"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"after"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"entityType"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"actionType"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"actorEmail"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"fromDatetime"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"DateTime"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"toDatetime"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"DateTime"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"search"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allActionLogs"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"Variable","name":{"kind":"Name","value":"first"}}},{"kind":"Argument","name":{"kind":"Name","value":"after"},"value":{"kind":"Variable","name":{"kind":"Name","value":"after"}}},{"kind":"Argument","name":{"kind":"Name","value":"entityType"},"value":{"kind":"Variable","name":{"kind":"Name","value":"entityType"}}},{"kind":"Argument","name":{"kind":"Name","value":"actionType"},"value":{"kind":"Variable","name":{"kind":"Name","value":"actionType"}}},{"kind":"Argument","name":{"kind":"Name","value":"actorEmail"},"value":{"kind":"Variable","name":{"kind":"Name","value":"actorEmail"}}},{"kind":"Argument","name":{"kind":"Name","value":"fromDatetime"},"value":{"kind":"Variable","name":{"kind":"Name","value":"fromDatetime"}}},{"kind":"Argument","name":{"kind":"Name","value":"toDatetime"},"value":{"kind":"Variable","name":{"kind":"Name","value":"toDatetime"}}},{"kind":"Argument","name":{"kind":"Name","value":"search"},"value":{"kind":"Variable","name":{"kind":"Name","value":"search"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"actionLogFragment"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"pageInfo"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"hasNextPage"}},{"kind":"Field","name":{"kind":"Name","value":"endCursor"}}]}},{"kind":"Field","name":{"kind":"Name","value":"totalCount"}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"actionLogFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"ActionLogType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"actionType"}},{"kind":"Field","name":{"kind":"Name","value":"entityType"}},{"kind":"Field","name":{"kind":"Name","value":"entityId"}},{"kind":"Field","name":{"kind":"Name","value":"entityName"}},{"kind":"Field","name":{"kind":"Name","value":"actorType"}},{"kind":"Field","name":{"kind":"Name","value":"actorEmail"}},{"kind":"Field","name":{"kind":"Name","value":"changes"}},{"kind":"Field","name":{"kind":"Name","value":"metadata"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]} as unknown as DocumentNode<AllActionLogsQueryQuery, AllActionLogsQueryQueryVariables>;
export const UpdateTenantActionLoggingMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"updateTenantActionLoggingMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"enabled"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"Boolean"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateTenantActionLogging"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"enabled"},"value":{"kind":"Variable","name":{"kind":"Name","value":"enabled"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenant"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"actionLoggingEnabled"}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<UpdateTenantActionLoggingMutationMutation, UpdateTenantActionLoggingMutationMutationVariables>;
export const ExportActionLogsMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"exportActionLogsMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"entityType"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"actionType"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"actorEmail"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"fromDatetime"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"DateTime"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"toDatetime"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"DateTime"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"search"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"exportActionLogs"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"entityType"},"value":{"kind":"Variable","name":{"kind":"Name","value":"entityType"}}},{"kind":"Argument","name":{"kind":"Name","value":"actionType"},"value":{"kind":"Variable","name":{"kind":"Name","value":"actionType"}}},{"kind":"Argument","name":{"kind":"Name","value":"actorEmail"},"value":{"kind":"Variable","name":{"kind":"Name","value":"actorEmail"}}},{"kind":"Argument","name":{"kind":"Name","value":"fromDatetime"},"value":{"kind":"Variable","name":{"kind":"Name","value":"fromDatetime"}}},{"kind":"Argument","name":{"kind":"Name","value":"toDatetime"},"value":{"kind":"Variable","name":{"kind":"Name","value":"toDatetime"}}},{"kind":"Argument","name":{"kind":"Name","value":"search"},"value":{"kind":"Variable","name":{"kind":"Name","value":"search"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"export"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"status"}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<ExportActionLogsMutationMutation, ExportActionLogsMutationMutationVariables>;
export const UpdateTenantMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"updateTenantMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateTenantMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateTenant"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tenant"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}}]}}]}}]}}]} as unknown as DocumentNode<UpdateTenantMutationMutation, UpdateTenantMutationMutationVariables>;
export const CreateTenantInvitationMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"createTenantInvitationMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"CreateTenantInvitationMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createTenantInvitation"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<CreateTenantInvitationMutationMutation, CreateTenantInvitationMutationMutationVariables>;
export const AllPermissionsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"allPermissionsQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allPermissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"category"}},{"kind":"Field","name":{"kind":"Name","value":"categoryLabel"}},{"kind":"Field","name":{"kind":"Name","value":"categoryDescription"}},{"kind":"Field","name":{"kind":"Name","value":"sortOrder"}}]}}]}}]}}]}}]} as unknown as DocumentNode<AllPermissionsQueryQuery, AllPermissionsQueryQueryVariables>;
export const AllOrganizationRolesQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"allOrganizationRolesQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allOrganizationRoles"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"color"}},{"kind":"Field","name":{"kind":"Name","value":"systemRoleType"}},{"kind":"Field","name":{"kind":"Name","value":"isSystemRole"}},{"kind":"Field","name":{"kind":"Name","value":"isOwnerRole"}},{"kind":"Field","name":{"kind":"Name","value":"memberCount"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"category"}}]}}]}}]}}]}}]}}]} as unknown as DocumentNode<AllOrganizationRolesQueryQuery, AllOrganizationRolesQueryQueryVariables>;
export const OrganizationRoleQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"organizationRoleQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"organizationRole"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"color"}},{"kind":"Field","name":{"kind":"Name","value":"systemRoleType"}},{"kind":"Field","name":{"kind":"Name","value":"isSystemRole"}},{"kind":"Field","name":{"kind":"Name","value":"isOwnerRole"}},{"kind":"Field","name":{"kind":"Name","value":"memberCount"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"category"}}]}}]}}]}}]} as unknown as DocumentNode<OrganizationRoleQueryQuery, OrganizationRoleQueryQueryVariables>;
export const CurrentUserPermissionsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"currentUserPermissionsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"currentUserPermissions"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}]}]}}]} as unknown as DocumentNode<CurrentUserPermissionsQueryQuery, CurrentUserPermissionsQueryQueryVariables>;
export const CurrentUserOrganizationRolesQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"currentUserOrganizationRolesQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"currentUserOrganizationRoles"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"color"}},{"kind":"Field","name":{"kind":"Name","value":"isSystemRole"}},{"kind":"Field","name":{"kind":"Name","value":"isOwnerRole"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"category"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"currentUserPermissions"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}]}]}}]} as unknown as DocumentNode<CurrentUserOrganizationRolesQueryQuery, CurrentUserOrganizationRolesQueryQueryVariables>;
export const CreateOrganizationRoleMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"createOrganizationRoleMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"name"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"description"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"color"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"RoleColor"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"permissionIds"}},"type":{"kind":"NonNullType","type":{"kind":"ListType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"createOrganizationRole"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"name"},"value":{"kind":"Variable","name":{"kind":"Name","value":"name"}}},{"kind":"Argument","name":{"kind":"Name","value":"description"},"value":{"kind":"Variable","name":{"kind":"Name","value":"description"}}},{"kind":"Argument","name":{"kind":"Name","value":"color"},"value":{"kind":"Variable","name":{"kind":"Name","value":"color"}}},{"kind":"Argument","name":{"kind":"Name","value":"permissionIds"},"value":{"kind":"Variable","name":{"kind":"Name","value":"permissionIds"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"role"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"color"}},{"kind":"Field","name":{"kind":"Name","value":"memberCount"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"category"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<CreateOrganizationRoleMutationMutation, CreateOrganizationRoleMutationMutationVariables>;
export const UpdateOrganizationRoleMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"updateOrganizationRoleMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"name"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"description"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"color"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"RoleColor"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"permissionIds"}},"type":{"kind":"ListType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateOrganizationRole"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"name"},"value":{"kind":"Variable","name":{"kind":"Name","value":"name"}}},{"kind":"Argument","name":{"kind":"Name","value":"description"},"value":{"kind":"Variable","name":{"kind":"Name","value":"description"}}},{"kind":"Argument","name":{"kind":"Name","value":"color"},"value":{"kind":"Variable","name":{"kind":"Name","value":"color"}}},{"kind":"Argument","name":{"kind":"Name","value":"permissionIds"},"value":{"kind":"Variable","name":{"kind":"Name","value":"permissionIds"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"role"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"color"}},{"kind":"Field","name":{"kind":"Name","value":"memberCount"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"category"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<UpdateOrganizationRoleMutationMutation, UpdateOrganizationRoleMutationMutationVariables>;
export const DeleteOrganizationRoleMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"deleteOrganizationRoleMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"replacementRoleId"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"deleteOrganizationRole"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"replacementRoleId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"replacementRoleId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"affectedMemberCount"}}]}}]}}]} as unknown as DocumentNode<DeleteOrganizationRoleMutationMutation, DeleteOrganizationRoleMutationMutationVariables>;
export const AssignRolesToMemberMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"assignRolesToMemberMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"membershipId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"roleIds"}},"type":{"kind":"NonNullType","type":{"kind":"ListType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"assignRolesToMember"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"membershipId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"membershipId"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"roleIds"},"value":{"kind":"Variable","name":{"kind":"Name","value":"roleIds"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"membership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"organizationRoles"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"color"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<AssignRolesToMemberMutationMutation, AssignRolesToMemberMutationMutationVariables>;
export const RemoveRoleFromMemberMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"removeRoleFromMemberMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"membershipId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"roleId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"removeRoleFromMember"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"membershipId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"membershipId"}}},{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"roleId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"roleId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"membership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"organizationRoles"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"color"}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<RemoveRoleFromMemberMutationMutation, RemoveRoleFromMemberMutationMutationVariables>;
export const AuthConfirmUserEmailMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"authConfirmUserEmailMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ConfirmEmailMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"confirm"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<AuthConfirmUserEmailMutationMutation, AuthConfirmUserEmailMutationMutationVariables>;
export const DashboardStatsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"dashboardStatsQuery"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"allCrudDemoItems"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"100"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"createdBy"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}}]}}]}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"allDocumentDemoItems"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"100"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"allNotifications"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"100"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"type"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}},{"kind":"Field","name":{"kind":"Name","value":"readAt"}}]}}]}}]}},{"kind":"Field","name":{"kind":"Name","value":"tenant"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"userMemberships"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"role"}},{"kind":"Field","name":{"kind":"Name","value":"invitationAccepted"}}]}}]}}]}}]} as unknown as DocumentNode<DashboardStatsQueryQuery, DashboardStatsQueryQueryVariables>;
export const ActiveSessionsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"ActiveSessionsQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"mySessions"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"first"},"value":{"kind":"IntValue","value":"50"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"edges"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"node"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"sessionId"}},{"kind":"Field","name":{"kind":"Name","value":"deviceName"}},{"kind":"Field","name":{"kind":"Name","value":"deviceType"}},{"kind":"Field","name":{"kind":"Name","value":"browser"}},{"kind":"Field","name":{"kind":"Name","value":"operatingSystem"}},{"kind":"Field","name":{"kind":"Name","value":"ipAddress"}},{"kind":"Field","name":{"kind":"Name","value":"location"}},{"kind":"Field","name":{"kind":"Name","value":"isActive"}},{"kind":"Field","name":{"kind":"Name","value":"isCurrent"}},{"kind":"Field","name":{"kind":"Name","value":"lastActivityAt"}},{"kind":"Field","name":{"kind":"Name","value":"expiresAt"}},{"kind":"Field","name":{"kind":"Name","value":"createdAt"}}]}}]}}]}}]}}]} as unknown as DocumentNode<ActiveSessionsQueryQuery, ActiveSessionsQueryQueryVariables>;
export const RevokeSessionMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"RevokeSessionMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"sessionId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"reason"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"revokeSession"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"sessionId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"sessionId"}}},{"kind":"Argument","name":{"kind":"Name","value":"reason"},"value":{"kind":"Variable","name":{"kind":"Name","value":"reason"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<RevokeSessionMutationMutation, RevokeSessionMutationMutationVariables>;
export const RevokeAllSessionsMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"RevokeAllSessionsMutation"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"revokeAllSessions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}},{"kind":"Field","name":{"kind":"Name","value":"revokedCount"}}]}}]}}]} as unknown as DocumentNode<RevokeAllSessionsMutationMutation, RevokeAllSessionsMutationMutationVariables>;
export const AuthChangePasswordMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"authChangePasswordMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ChangePasswordMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"changePassword"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"access"}},{"kind":"Field","name":{"kind":"Name","value":"refresh"}}]}}]}}]} as unknown as DocumentNode<AuthChangePasswordMutationMutation, AuthChangePasswordMutationMutationVariables>;
export const ConnectedAppsQueryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"ConnectedAppsQuery"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"myConnectedApps"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"shared"}},{"kind":"Field","name":{"kind":"Name","value":"connected"}},{"kind":"Field","name":{"kind":"Name","value":"firstConnectedAt"}},{"kind":"Field","name":{"kind":"Name","value":"lastUsedAt"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"kind"}},{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"allowed"}}]}}]}}]}}]} as unknown as DocumentNode<ConnectedAppsQueryQuery, ConnectedAppsQueryQueryVariables>;
export const UpdateConnectedAppMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"UpdateConnectedAppMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"id"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"permission"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"allowed"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Boolean"}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"connected"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"Boolean"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateConnectedApp"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"id"},"value":{"kind":"Variable","name":{"kind":"Name","value":"id"}}},{"kind":"Argument","name":{"kind":"Name","value":"permission"},"value":{"kind":"Variable","name":{"kind":"Name","value":"permission"}}},{"kind":"Argument","name":{"kind":"Name","value":"allowed"},"value":{"kind":"Variable","name":{"kind":"Name","value":"allowed"}}},{"kind":"Argument","name":{"kind":"Name","value":"connected"},"value":{"kind":"Variable","name":{"kind":"Name","value":"connected"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"connectedApp"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"name"}},{"kind":"Field","name":{"kind":"Name","value":"shared"}},{"kind":"Field","name":{"kind":"Name","value":"connected"}},{"kind":"Field","name":{"kind":"Name","value":"permissions"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"code"}},{"kind":"Field","name":{"kind":"Name","value":"kind"}},{"kind":"Field","name":{"kind":"Name","value":"title"}},{"kind":"Field","name":{"kind":"Name","value":"description"}},{"kind":"Field","name":{"kind":"Name","value":"allowed"}}]}}]}}]}}]}}]} as unknown as DocumentNode<UpdateConnectedAppMutationMutation, UpdateConnectedAppMutationMutationVariables>;
export const AuthUpdateUserProfileMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"authUpdateUserProfileMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"UpdateCurrentUserMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"updateCurrentUser"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"userProfile"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"user"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"FragmentSpread","name":{"kind":"Name","value":"commonQueryCurrentUserFragment"}}]}}]}}]}}]}},{"kind":"FragmentDefinition","name":{"kind":"Name","value":"commonQueryCurrentUserFragment"},"typeCondition":{"kind":"NamedType","name":{"kind":"Name","value":"CurrentUserType"}},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"id"}},{"kind":"Field","name":{"kind":"Name","value":"email"}},{"kind":"Field","name":{"kind":"Name","value":"firstName"}},{"kind":"Field","name":{"kind":"Name","value":"lastName"}},{"kind":"Field","name":{"kind":"Name","value":"language"}},{"kind":"Field","name":{"kind":"Name","value":"appearance"}},{"kind":"Field","name":{"kind":"Name","value":"themePreset"}},{"kind":"Field","name":{"kind":"Name","value":"roles"}},{"kind":"Field","name":{"kind":"Name","value":"avatar"}},{"kind":"Field","name":{"kind":"Name","value":"otpVerified"}},{"kind":"Field","name":{"kind":"Name","value":"otpEnabled"}}]}}]} as unknown as DocumentNode<AuthUpdateUserProfileMutationMutation, AuthUpdateUserProfileMutationMutationVariables>;
export const LoginFormMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"loginFormMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ObtainTokenMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"tokenAuth"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"access"}},{"kind":"Field","name":{"kind":"Name","value":"refresh"}},{"kind":"Field","name":{"kind":"Name","value":"otpAuthToken"}}]}}]}}]} as unknown as DocumentNode<LoginFormMutationMutation, LoginFormMutationMutationVariables>;
export const AuthRequestPasswordResetConfirmMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"authRequestPasswordResetConfirmMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"PasswordResetConfirmationMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"passwordResetConfirm"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<AuthRequestPasswordResetConfirmMutationMutation, AuthRequestPasswordResetConfirmMutationMutationVariables>;
export const AuthRequestPasswordResetMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"authRequestPasswordResetMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"PasswordResetMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"passwordReset"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<AuthRequestPasswordResetMutationMutation, AuthRequestPasswordResetMutationMutationVariables>;
export const AuthSignupMutationDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"authSignupMutation"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"SingUpMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"signUp"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"access"}},{"kind":"Field","name":{"kind":"Name","value":"refresh"}}]}}]}}]} as unknown as DocumentNode<AuthSignupMutationMutation, AuthSignupMutationMutationVariables>;
export const GenerateOtpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"generateOtp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"GenerateOTPMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"generateOtp"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"base32"}},{"kind":"Field","name":{"kind":"Name","value":"otpauthUrl"}}]}}]}}]} as unknown as DocumentNode<GenerateOtpMutation, GenerateOtpMutationVariables>;
export const VerifyOtpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"verifyOtp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"VerifyOTPMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"verifyOtp"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"otpVerified"}}]}}]}}]} as unknown as DocumentNode<VerifyOtpMutation, VerifyOtpMutationVariables>;
export const ValidateOtpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"validateOtp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ValidateOTPMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"validateOtp"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"access"}},{"kind":"Field","name":{"kind":"Name","value":"refresh"}}]}}]}}]} as unknown as DocumentNode<ValidateOtpMutation, ValidateOtpMutationVariables>;
export const DisableOtpDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"mutation","name":{"kind":"Name","value":"disableOtp"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"input"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"DisableOTPMutationInput"}}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"disableOtp"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"input"},"value":{"kind":"Variable","name":{"kind":"Name","value":"input"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ok"}}]}}]}}]} as unknown as DocumentNode<DisableOtpMutation, DisableOtpMutationVariables>;
export const SigmaRailStockPageDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SigmaRailStockPage"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"ticker"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"asOfDate"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"sigmarailStockSummary"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"ticker"},"value":{"kind":"Variable","name":{"kind":"Name","value":"ticker"}}},{"kind":"Argument","name":{"kind":"Name","value":"asOfDate"},"value":{"kind":"Variable","name":{"kind":"Name","value":"asOfDate"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"ticker"}},{"kind":"Field","name":{"kind":"Name","value":"asOfDate"}},{"kind":"Field","name":{"kind":"Name","value":"requestedAsOfDate"}},{"kind":"Field","name":{"kind":"Name","value":"latestAvailableDate"}},{"kind":"Field","name":{"kind":"Name","value":"latestLoadedDate"}},{"kind":"Field","name":{"kind":"Name","value":"availabilityStatus"}},{"kind":"Field","name":{"kind":"Name","value":"hasEarlierBars"}},{"kind":"Field","name":{"kind":"Name","value":"names"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"companyName"}},{"kind":"Field","name":{"kind":"Name","value":"exchange"}},{"kind":"Field","name":{"kind":"Name","value":"sector"}},{"kind":"Field","name":{"kind":"Name","value":"industry"}}]}},{"kind":"Field","name":{"kind":"Name","value":"listing"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"isdelisted"}},{"kind":"Field","name":{"kind":"Name","value":"companysite"}},{"kind":"Field","name":{"kind":"Name","value":"secfilings"}}]}},{"kind":"Field","name":{"kind":"Name","value":"price"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"close"}},{"kind":"Field","name":{"kind":"Name","value":"sma50d"}},{"kind":"Field","name":{"kind":"Name","value":"sma200d"}},{"kind":"Field","name":{"kind":"Name","value":"high52w"}},{"kind":"Field","name":{"kind":"Name","value":"low52w"}},{"kind":"Field","name":{"kind":"Name","value":"avgVol50d"}},{"kind":"Field","name":{"kind":"Name","value":"atr14Pct"}},{"kind":"Field","name":{"kind":"Name","value":"priceVs52wHigh"}}]}},{"kind":"Field","name":{"kind":"Name","value":"strength"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"perf5d"}},{"kind":"Field","name":{"kind":"Name","value":"perf1m"}},{"kind":"Field","name":{"kind":"Name","value":"perf3m"}},{"kind":"Field","name":{"kind":"Name","value":"perf6m"}},{"kind":"Field","name":{"kind":"Name","value":"perf1y"}},{"kind":"Field","name":{"kind":"Name","value":"rsRating"}},{"kind":"Field","name":{"kind":"Name","value":"industryGroupRank"}}]}},{"kind":"Field","name":{"kind":"Name","value":"ratings"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"technicalRating"}},{"kind":"Field","name":{"kind":"Name","value":"setupQualityRating"}},{"kind":"Field","name":{"kind":"Name","value":"growthRating"}},{"kind":"Field","name":{"kind":"Name","value":"overallScore"}}]}},{"kind":"Field","name":{"kind":"Name","value":"valuation"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"marketcap"}},{"kind":"Field","name":{"kind":"Name","value":"pe"}},{"kind":"Field","name":{"kind":"Name","value":"ps"}}]}},{"kind":"Field","name":{"kind":"Name","value":"growth"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"arqRevenueGrowthYoy"}},{"kind":"Field","name":{"kind":"Name","value":"arqEpsGrowthYoy"}},{"kind":"Field","name":{"kind":"Name","value":"aryRevenueYoyGrowth"}},{"kind":"Field","name":{"kind":"Name","value":"aryEpsGrowthYoy"}}]}},{"kind":"Field","name":{"kind":"Name","value":"restated"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"mrtGrossmargin"}},{"kind":"Field","name":{"kind":"Name","value":"mrtNetmargin"}},{"kind":"Field","name":{"kind":"Name","value":"mrtRoe"}},{"kind":"Field","name":{"kind":"Name","value":"mrtRoic"}},{"kind":"Field","name":{"kind":"Name","value":"mrqDe"}}]}},{"kind":"Field","name":{"kind":"Name","value":"ownership"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"instShrholders"}},{"kind":"Field","name":{"kind":"Name","value":"instShrholdersQoqPct"}},{"kind":"Field","name":{"kind":"Name","value":"instCalendardate"}}]}},{"kind":"Field","name":{"kind":"Name","value":"quarters"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"reportperiod"}},{"kind":"Field","name":{"kind":"Name","value":"datekey"}},{"kind":"Field","name":{"kind":"Name","value":"revenueusd"}},{"kind":"Field","name":{"kind":"Name","value":"epsdilUsd"}},{"kind":"Field","name":{"kind":"Name","value":"grossmargin"}},{"kind":"Field","name":{"kind":"Name","value":"netmargin"}}]}},{"kind":"Field","name":{"kind":"Name","value":"years"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"reportperiod"}},{"kind":"Field","name":{"kind":"Name","value":"datekey"}},{"kind":"Field","name":{"kind":"Name","value":"revenueusd"}},{"kind":"Field","name":{"kind":"Name","value":"epsdilUsd"}}]}},{"kind":"Field","name":{"kind":"Name","value":"bars"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"sessions"},"value":{"kind":"IntValue","value":"1260"}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"date"}},{"kind":"Field","name":{"kind":"Name","value":"open"}},{"kind":"Field","name":{"kind":"Name","value":"high"}},{"kind":"Field","name":{"kind":"Name","value":"low"}},{"kind":"Field","name":{"kind":"Name","value":"close"}},{"kind":"Field","name":{"kind":"Name","value":"volume"}},{"kind":"Field","name":{"kind":"Name","value":"sma50d"}},{"kind":"Field","name":{"kind":"Name","value":"sma200d"}},{"kind":"Field","name":{"kind":"Name","value":"ema21d"}},{"kind":"Field","name":{"kind":"Name","value":"spyClose"}}]}}]}}]}}]} as unknown as DocumentNode<SigmaRailStockPageQuery, SigmaRailStockPageQueryVariables>;
export const SigmaRailStockWholeHistoryDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SigmaRailStockWholeHistory"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"ticker"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"asOfDate"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"sigmarailStockSummary"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"ticker"},"value":{"kind":"Variable","name":{"kind":"Name","value":"ticker"}}},{"kind":"Argument","name":{"kind":"Name","value":"asOfDate"},"value":{"kind":"Variable","name":{"kind":"Name","value":"asOfDate"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"bars"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"date"}},{"kind":"Field","name":{"kind":"Name","value":"open"}},{"kind":"Field","name":{"kind":"Name","value":"high"}},{"kind":"Field","name":{"kind":"Name","value":"low"}},{"kind":"Field","name":{"kind":"Name","value":"close"}},{"kind":"Field","name":{"kind":"Name","value":"volume"}},{"kind":"Field","name":{"kind":"Name","value":"sma50d"}},{"kind":"Field","name":{"kind":"Name","value":"sma200d"}},{"kind":"Field","name":{"kind":"Name","value":"ema21d"}},{"kind":"Field","name":{"kind":"Name","value":"spyClose"}}]}}]}}]}}]} as unknown as DocumentNode<SigmaRailStockWholeHistoryQuery, SigmaRailStockWholeHistoryQueryVariables>;
export const SigmaRailStockLinksDocument = {"kind":"Document","definitions":[{"kind":"OperationDefinition","operation":"query","name":{"kind":"Name","value":"SigmaRailStockLinks"},"variableDefinitions":[{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"ID"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"ticker"}},"type":{"kind":"NonNullType","type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}},{"kind":"VariableDefinition","variable":{"kind":"Variable","name":{"kind":"Name","value":"asOfDate"}},"type":{"kind":"NamedType","name":{"kind":"Name","value":"String"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"sigmarailStockSummary"},"arguments":[{"kind":"Argument","name":{"kind":"Name","value":"tenantId"},"value":{"kind":"Variable","name":{"kind":"Name","value":"tenantId"}}},{"kind":"Argument","name":{"kind":"Name","value":"ticker"},"value":{"kind":"Variable","name":{"kind":"Name","value":"ticker"}}},{"kind":"Argument","name":{"kind":"Name","value":"asOfDate"},"value":{"kind":"Variable","name":{"kind":"Name","value":"asOfDate"}}}],"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"names"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"exchange"}}]}},{"kind":"Field","name":{"kind":"Name","value":"listing"},"selectionSet":{"kind":"SelectionSet","selections":[{"kind":"Field","name":{"kind":"Name","value":"isdelisted"}},{"kind":"Field","name":{"kind":"Name","value":"companysite"}},{"kind":"Field","name":{"kind":"Name","value":"secfilings"}}]}}]}}]}}]} as unknown as DocumentNode<SigmaRailStockLinksQuery, SigmaRailStockLinksQueryVariables>;