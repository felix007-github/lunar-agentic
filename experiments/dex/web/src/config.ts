import { createConfig, http, injected } from 'wagmi'
import { base } from 'wagmi/chains'

export const walletConfig = createConfig({
  chains: [base],
  connectors: [injected()],
  transports: {
    [base.id]: http(import.meta.env.VITE_BASE_RPC_URL || 'https://mainnet.base.org'),
  },
})
