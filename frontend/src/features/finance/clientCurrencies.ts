import { useGetClientCurrenciesQuery } from "./financeApi";

/** What a client already deals in: its contracts and its money may go on in it, hidden in Settings or not. */
export function useClientCurrencies(clientId: string) {
  const { currentData, isFetching, error, refetch } = useGetClientCurrenciesQuery(clientId, { skip: !clientId });
  return { codes: currentData?.currencies ?? [], loading: isFetching && !currentData, error: currentData ? undefined : error, retry: () => void refetch() };
}
