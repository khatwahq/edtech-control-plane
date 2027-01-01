import { holdRequest, useHeldRequest } from "./libraryRequests";
import { OF_THE_CARD, type VideoLibrary, libraryPath, videoApi } from "./videoApi";

/** The value on its way from the field to the request. A mutation's arguments stay in the Redux store, so it is never one of them. */
let handed = "";

const libraryKeyApi = videoApi.injectEndpoints({
  endpoints: (build) => ({
    /** The setup (or a new key) going on with the key that is handed over: a 202, like any other request. */
    sendLibraryKey: build.mutation<VideoLibrary, { clientId: string; action: "setup" | "rotate"; version: number }>({
      query: ({ clientId, action, version }) => {
        // held by this one request alone, also while the person types the code: the base query then sends it once more
        const library_key = handed;
        handed = "";
        return { url: libraryPath(clientId, `${action}/`), method: "POST", body: { version, library_key } };
      },
      extraOptions: OF_THE_CARD,
      onQueryStarted: holdRequest, // that one was sent, never the value
    }),
  }),
});

const { useSendLibraryKeyMutation } = libraryKeyApi;

/** Sends the key once. What comes back of a refusal is its code and status: a message of the server is dropped, in case it repeats the value. */
export function useSendLibraryKey(clientId: string) {
  const [send] = useSendLibraryKeyMutation();
  const { once } = useHeldRequest(clientId);
  return {
    /** Null: not sent, as another request is not done yet. */
    send: async (args: { clientId: string; action: "setup" | "rotate"; version: number }, value: string): Promise<{ error?: { code?: string; status?: number } } | null> => {
      const sent = once(() => { handed = value; return send(args); });
      if (!sent) return null;
      try {
        const { error } = await sent;
        if (!error) return {};
        const { code, status } = error as { code?: string; status?: number };
        return { error: { code, status } };
      } finally {
        handed = "";
        sent.reset(); // the answer leaves the store too
      }
    },
  };
}
