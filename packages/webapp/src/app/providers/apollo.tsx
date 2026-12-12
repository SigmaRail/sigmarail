import { ApolloProvider as Provider } from '@apollo/client/react';
import { NETWORK_ERROR_TOAST, NETWORK_RECOVERED, apolloClient, apolloEmitter } from '@sb/webapp-api-client';
import { useLocales } from '@sb/webapp-core/hooks';
import { ToastEmitterActions } from '@sb/webapp-core/toast/toastProvider/toastProvider.types';
import { useToast } from '@sb/webapp-core/toast/useToast';
import { ReactNode, useEffect, useRef } from 'react';

export const ApolloProvider = ({ children }: { children: ReactNode }) => {
  const { toast, hideToast } = useToast();
  // Network-error toasts still showing; they come down once the server answers again (#874).
  const networkToasts = useRef<number[]>([]);
  const {
    locales: { language },
  } = useLocales();

  useEffect(() => {
    const add = (props: Parameters<typeof toast>[0]) => {
      const id = toast(props);
      if (props.description === NETWORK_ERROR_TOAST) networkToasts.current.push(id);
    };
    const recovered = () => {
      networkToasts.current.forEach((id) => hideToast(id));
      networkToasts.current = [];
    };
    apolloEmitter.addEventListener(ToastEmitterActions.ADD_TOAST, add);
    apolloEmitter.addEventListener(NETWORK_RECOVERED, recovered);

    return () => {
      apolloEmitter.removeEventListener(ToastEmitterActions.ADD_TOAST, add);
      apolloEmitter.removeEventListener(NETWORK_RECOVERED, recovered);
    };
  }, [toast, hideToast]);

  // Only a language the app offers reaches the context (#1087); keep the last one until then.
  useEffect(() => {
    if (language) localStorage.setItem('LOCALES_LANGUAGE', language);
  }, [language]);

  return <Provider client={apolloClient as any}>{children}</Provider>;
};
