import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useConnection, useBalance, useConnect, useConnectors, useDisconnect, useSwitchChain } from 'wagmi'
import { base } from 'wagmi/chains'
import { formatEther } from 'viem'

function WalletPanel() {
  const { address, chainId, isConnected, isConnecting, isReconnecting } = useConnection()
  const connectors = useConnectors()
  const { mutate: connect, isPending, error: connectError, reset: resetConnect } = useConnect()
  const { mutate: disconnect } = useDisconnect()
  const { mutate: switchChain, isPending: switching, error: switchError, reset: resetSwitch } = useSwitchChain()
  const [availableWallets, setAvailableWallets] = useState<string[]>([])
  const [copied, setCopied] = useState(false)
  const [copyError, setCopyError] = useState(false)
  const correctChain = chainId === base.id
  const balance = useBalance({
    address,
    chainId: base.id,
    query: { enabled: isConnected && correctChain, refetchInterval: 30_000 },
  })

  useEffect(() => {
    let active = true
    void Promise.allSettled(connectors.map((connector) => connector.getProvider()))
      .then((providers) => {
        if (active) setAvailableWallets(connectors.filter((_, index) => {
          const provider = providers[index]
          return provider.status === 'fulfilled' && Boolean(provider.value)
        }).map((connector) => connector.uid))
      })
    return () => { active = false }
  }, [connectors])

  useEffect(() => { setCopied(false); setCopyError(false) }, [address])

  async function copyAddress() {
    if (!address) return
    try {
      await navigator.clipboard.writeText(address)
      setCopied(true)
      setCopyError(false)
    } catch { setCopyError(true) }
  }

  const waiting = isPending || isConnecting || isReconnecting
  return (
    <section className="wallet-card" aria-labelledby="wallet-title">
      <div className="card-heading">
        <span className="eyebrow">YOUR WALLET</span>
        <span className={`badge ${isConnected && correctChain ? 'good' : ''}`}>
          <span className="dot" />{isConnected ? (correctChain ? 'Base 已连接' : '网络待切换') : '未连接'}
        </span>
      </div>
      <h2 id="wallet-title">{isConnected ? '你的链上账户' : '从连接钱包开始'}</h2>
      <p className="muted">{isConnected ? '查看 Base 网络的原生 ETH 余额。' : '连接浏览器钱包，读取公开地址与余额。'}</p>
      <div className="balance-box">
        <div className="coin">Ξ</div>
        <div><span className="muted small">ETH · Base</span>
          <div className="balance" aria-live="polite">
            {!isConnected || !correctChain ? '—' : balance.isPending ? '读取中…' : balance.isError ? '读取失败' : balance.data ? formatEther(balance.data.value) : '—'}
            <span> ETH</span>
          </div>
        </div>
      </div>
      {address && <div className="address-row"><code>{address}</code><button className="text-button" onClick={() => void copyAddress()}>{copied ? '已复制' : '复制'}</button></div>}
      {copyError && <p role="alert" className="error">复制失败，请手动复制上方地址。</p>}
      {!isConnected ? (
        <>
          <div className="wallet-options">
            {connectors.filter((connector) => availableWallets.includes(connector.uid)).map((connector) => <button key={connector.uid} className="primary" disabled={waiting} onClick={() => { resetConnect(); connect({ connector }) }}>{waiting ? '等待钱包确认…' : `连接 ${connector.name} ↗`}</button>)}
          </div>
          {availableWallets.length === 0 && <><button className="primary" disabled>未检测到浏览器钱包</button><p className="hint">请在安装了 MetaMask、Rabby 等钱包的浏览器中打开此页面。</p></>}
          {connectError && <p role="alert" className="error">连接未完成，请检查钱包后重试。{connectError.message.split('\n')[0]}</p>}
        </>
      ) : (
        <>
          {!correctChain ? <button className="primary" disabled={switching} onClick={() => { resetSwitch(); switchChain({ chainId: base.id }) }}>{switching ? '等待网络切换…' : '切换到 Base'}</button>
            : <button className="primary" disabled={balance.isFetching} onClick={() => void balance.refetch()}>{balance.isFetching ? '正在刷新…' : '刷新余额 ↻'}</button>}
          {switchError && <p role="alert" className="error">网络切换未完成，请重试或在钱包中手动选择 Base。</p>}
          {correctChain && balance.isError && <p role="alert" className="error">RPC 暂时不可用，请稍后刷新余额。</p>}
          <button className="disconnect" onClick={() => { disconnect(); resetConnect(); resetSwitch() }}>断开连接</button>
        </>
      )}
      <div className="card-footer">只读连接 · 不会请求代币授权或发送交易</div>
    </section>
  )
}

export function App() {
  const health = useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const response = await fetch('/api/health', { signal: AbortSignal.timeout(5000) })
      if (!response.ok) throw new Error('服务暂时不可用')
      const data: unknown = await response.json()
      if (typeof data !== 'object' || data === null || !('status' in data) || data.status !== 'ok') throw new Error('服务响应异常')
      return data
    },
    refetchInterval: 30_000,
    retry: 1,
  })
  return (
    <div className="shell">
      <header><a className="brand" href="/" aria-label="DEX Lab 首页"><span className="brand-mark">↗</span> DEX<span className="brand-light">LAB</span></a><span className="header-label">链上交易，从原理到实践</span><span className="network-pill"><span className="base-mark" /> Base Mainnet</span></header>
      <main>
        <div className="intro"><span className="eyebrow accent">01 / WALLET FOUNDATIONS</span><h1>你的第一站，<br /><span>链上账户。</span></h1><p>把钱包、网络和资产连接起来。<br />从每一个可验证的状态，开始构建可靠的 Swap。</p><div className="intro-note"><span>↳</span> 第一阶段 · 钱包与网络</div></div>
        <WalletPanel />
        <section className="roadmap" aria-label="开发路线"><div><span className="step-number active">01</span><h3>连接与读取</h3><p>钱包 · 网络 · ETH 余额</p><span className="step-state">当前阶段</span></div><div><span className="step-number">02</span><h3>资产与报价</h3><p>代币精度 · 余额 · 实时报价</p><span className="muted small">下一步</span></div><div><span className="step-number">03</span><h3>可靠的兑换</h3><p>授权 · 签名 · 交易恢复</p><span className="muted small">后续阶段</span></div></section>
      </main>
      <footer><span>DEX LAB <span className="muted">/ 学习项目 · v0.1</span></span><span className="service-state" role="status"><span className={`dot ${health.isSuccess ? 'online' : ''}`} />Python 服务：{health.isPending ? '检查中' : health.isError ? '未连接' : '已连接'}{health.isError && <button className="text-button" onClick={() => void health.refetch()}>重试</button>}</span></footer>
    </div>
  )
}
