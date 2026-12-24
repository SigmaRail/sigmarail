import { useMutation, useQuery } from '@apollo/client/react';
import { gql } from '@sb/webapp-api-client/graphql';
import { Button } from '@sb/webapp-core/components/buttons';
import { Badge } from '@sb/webapp-core/components/ui/badge';
import { Switch } from '@sb/webapp-core/components/ui/switch';
import { useToast } from '@sb/webapp-core/toast/useToast';
import { Loader2 } from 'lucide-react';
import { FormattedDate, FormattedMessage, useIntl } from 'react-intl';

export const CONNECTED_APPS_QUERY = gql(`
  query ConnectedAppsQuery {
    myConnectedApps {
      id
      name
      shared
      connected
      firstConnectedAt
      lastUsedAt
      permissions {
        code
        kind
        title
        description
        allowed
      }
    }
  }
`);

export const UPDATE_CONNECTED_APP_MUTATION = gql(`
  mutation UpdateConnectedAppMutation($id: ID!, $permissions: [String!], $connected: Boolean) {
    updateConnectedApp(id: $id, permissions: $permissions, connected: $connected) {
      connectedApp {
        id
        name
        shared
        connected
        permissions {
          code
          kind
          title
          description
          allowed
        }
      }
    }
  }
`);

interface App {
  id: string;
  name: string;
  shared: boolean;
  connected: boolean;
  firstConnectedAt: string;
  lastUsedAt: string;
  permissions: { code: string; kind: string; title: string; description: string; allowed: boolean }[];
}

const ConnectedApp = ({ app }: { app: App }) => {
  const { toast } = useToast();
  const intl = useIntl();
  const [updateApp, { loading: saving }] = useMutation(UPDATE_CONNECTED_APP_MUTATION, {
    onError: () => {
      toast({
        description: intl.formatMessage(
          {
            defaultMessage: "The change to {app} wasn't saved. Try again.",
            id: 'Connected apps / Change not saved',
          },
          { app: app.name }
        ),
        variant: 'destructive',
      });
    },
  });

  const setAllowed = (code: string, allowed: boolean) => {
    const kept = app.permissions.filter((permission) => permission.allowed && permission.code !== code);
    updateApp({
      variables: {
        id: app.id,
        permissions: [...kept.map((permission) => permission.code), ...(allowed ? [code] : [])],
      },
    });
  };

  const setConnected = async (connected: boolean) => {
    const result = await updateApp({ variables: { id: app.id, connected } });
    if (!result?.data?.updateConnectedApp) return;
    toast({
      description: connected
        ? intl.formatMessage(
            { defaultMessage: '{app} is allowed again.', id: 'Connected apps / Allowed again' },
            { app: app.name }
          )
        : intl.formatMessage(
            { defaultMessage: '{app} is disconnected.', id: 'Connected apps / Disconnected notice' },
            { app: app.name }
          ),
      variant: 'success',
    });
  };

  const groups = [
    {
      kind: 'read',
      heading: <FormattedMessage defaultMessage="Can see" id="Connected apps / Can see" />,
    },
    {
      kind: 'write',
      heading: <FormattedMessage defaultMessage="Can change" id="Connected apps / Can change" />,
    },
  ];

  return (
    <section aria-label={app.name} className="space-y-4 rounded-lg border p-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h4 className="min-w-0 break-words text-sm font-medium">{app.name}</h4>
            {!app.connected && (
              <Badge variant="secondary" className="text-xs">
                <FormattedMessage defaultMessage="Disconnected" id="Connected apps / Disconnected badge" />
              </Badge>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            <FormattedMessage
              defaultMessage="Listed here since {first}. Last used {last}."
              id="Connected apps / Dates"
              values={{
                first: <FormattedDate value={app.firstConnectedAt} dateStyle="medium" />,
                last: <FormattedDate value={app.lastUsedAt} dateStyle="medium" timeStyle="short" />,
              }}
            />
          </p>
          {app.shared && (
            <p className="text-xs text-muted-foreground">
              <FormattedMessage
                defaultMessage="SigmaRail couldn't identify this app. Apps it can't identify share this entry, so a change here applies to all of them."
                id="Connected apps / Shared entry"
              />
            </p>
          )}
        </div>
        <Button variant="outline" size="sm" disabled={saving} onClick={() => setConnected(!app.connected)}>
          {app.connected ? (
            <FormattedMessage defaultMessage="Disconnect" id="Connected apps / Disconnect" />
          ) : (
            <FormattedMessage defaultMessage="Allow again" id="Connected apps / Allow again" />
          )}
        </Button>
      </div>

      {app.connected ? (
        groups.map(({ kind, heading }) => (
          <div key={kind} className="space-y-3">
            <h5 className="text-xs font-medium text-muted-foreground">{heading}</h5>
            {app.permissions
              .filter((permission) => permission.kind === kind)
              .map((permission) => {
                const id = `${app.id}-${permission.code}`;
                return (
                  <div key={permission.code} className="flex items-center justify-between gap-4">
                    <div>
                      <label htmlFor={id} className="text-sm">
                        {permission.title}
                      </label>
                      <p id={`${id}-description`} className="text-xs text-muted-foreground">
                        {permission.description}
                      </p>
                    </div>
                    <Switch
                      id={id}
                      aria-describedby={`${id}-description`}
                      checked={permission.allowed}
                      disabled={saving}
                      onCheckedChange={(allowed) => setAllowed(permission.code, allowed)}
                    />
                  </div>
                );
              })}
          </div>
        ))
      ) : (
        <p className="text-sm text-muted-foreground">
          <FormattedMessage
            defaultMessage="This app can't read or change anything in SigmaRail. If you allow it again, it gets the same permissions as before. If you sign in to SigmaRail from the app again, it may appear here as a new app, with the permissions a new app starts with."
            id="Connected apps / Disconnected explanation"
          />
        </p>
      )}
    </section>
  );
};

/** Every app that uses SigmaRail as this person, and what each may do (ADR 0146). */
export const ConnectedApps = () => {
  const { data, loading, error } = useQuery(CONNECTED_APPS_QUERY, { fetchPolicy: 'cache-and-network' });

  if (loading && !data) {
    return (
      <div className="flex items-center justify-center py-8">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <p role="alert" className="py-2 text-sm text-destructive">
        <FormattedMessage
          defaultMessage="Your connected apps couldn't be loaded. Reload the page to try again."
          id="Connected apps / Not loaded"
        />
      </p>
    );
  }

  const apps = data.myConnectedApps as App[];

  return (
    <div className="space-y-4">
      {apps.length === 0 && (
        <p className="py-2 text-sm text-muted-foreground">
          <FormattedMessage
            defaultMessage="No app is listed yet. An app appears here the next time it uses SigmaRail."
            id="Connected apps / None"
          />
        </p>
      )}
      {apps.map((app) => (
        <ConnectedApp key={app.id} app={app} />
      ))}
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>
          <FormattedMessage defaultMessage="Each app gives its own name. SigmaRail doesn't check it." id="Connected apps / Names" />
        </p>
        <p>
          <FormattedMessage
            defaultMessage="Every connected app can see your name, email address, picture and language, and whether two-factor authentication is on. It can also see your organizations, their billing email addresses, and your role and permissions in each."
            id="Connected apps / Always"
          />
        </p>
        <p>
          <FormattedMessage
            defaultMessage="No app can change these permissions, your sign-in or security settings, billing or your organization, start paper trading, sell positions, or override a Validator rejection."
            id="Connected apps / Never"
          />
        </p>
      </div>
    </div>
  );
};
