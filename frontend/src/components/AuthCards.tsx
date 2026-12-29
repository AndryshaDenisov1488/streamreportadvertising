import { Card } from 'antd'
import type { PropsWithChildren } from 'react'

import { BrandLogo } from '@/components/BrandLogo'

export function SignInCard({ children }: PropsWithChildren) {
  return (
    <div
      style={{
        minHeight: '100dvh',
        display: 'grid',
        placeItems: 'center',
        padding: 24,
        paddingTop: 'max(24px, env(safe-area-inset-top, 0px))',
        paddingBottom: 'max(24px, env(safe-area-inset-bottom, 0px))',
        background: 'radial-gradient(1200px 600px at 20% 0%, rgba(61,126,255,0.18), transparent), #f5f7fa',
      }}
    >
      <Card
        style={{ width: 420, maxWidth: '100%', borderColor: '#e2e8f0', background: '#ffffff' }}
        bordered
      >
        <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 20 }}>
          <BrandLogo height={40} style={{ maxWidth: 'min(100%, 260px)' }} />
        </div>
        {children}
      </Card>
    </div>
  )
}

export function SetPasswordCard({ children }: PropsWithChildren) {
  return (
    <div
      style={{
        minHeight: '100dvh',
        padding: 24,
        paddingTop: 'max(24px, env(safe-area-inset-top, 0px))',
        background:
          'radial-gradient(1200px 600px at 20% 0%, rgba(61,126,255,0.18), transparent), #f5f7fa',
      }}
    >
      <div style={{ maxWidth: 480, margin: '0 auto' }}>
        <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 20 }}>
          <BrandLogo height={36} />
        </div>
        <Card style={{ borderColor: '#e2e8f0', background: '#ffffff' }}>
          {children}
        </Card>
      </div>
    </div>
  )
}
