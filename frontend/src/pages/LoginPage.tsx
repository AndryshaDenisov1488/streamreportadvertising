import { LockOutlined, UserOutlined } from '@ant-design/icons'
import { App as AntApp, Button, Form, Input, Typography } from 'antd'
import React from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'

import { SignInCard } from '@/components/AuthCards'
import { useAuth } from '@/auth/AuthContext'

export const LoginPage: React.FC = () => {
  const { user, login } = useAuth()
  const nav = useNavigate()
  const { message } = AntApp.useApp()

  if (user) {
    return <Navigate to="/" replace />
  }

  const handleFinish = async (values: { login: string; password: string }) => {
    try {
      await login(values.login, values.password)
      nav('/', { replace: true })
    } catch (e) {
      message.error(e instanceof Error ? e.message : 'Ошибка входа')
    }
  }

  return (
    <SignInCard>
      <Typography.Title level={3} style={{ marginTop: 0, color: '#0f172a', textAlign: 'center' }}>
        Панель эфиров
      </Typography.Title>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 24 }}>
        Войдите для продолжения.
      </Typography.Paragraph>
      <Form layout="vertical" onFinish={handleFinish} requiredMark="optional">
        <Form.Item
          name="login"
          label="Логин или почта"
          rules={[{ required: true, whitespace: true, message: 'Укажите логин или почту' }]}
        >
          <Input size="large" prefix={<UserOutlined />} placeholder="Логин или email" autoComplete="username" />
        </Form.Item>
        <Form.Item name="password" label="Пароль" rules={[{ required: true, message: 'Введите пароль' }]}>
          <Input.Password
            size="large"
            prefix={<LockOutlined />}
            placeholder="••••••••"
            autoComplete="current-password"
          />
        </Form.Item>
        <Button type="primary" htmlType="submit" size="large" block>
          Войти
        </Button>
        <div style={{ marginTop: 16, textAlign: 'center' }}>
          <Link to="/forgot-password">Забыли пароль?</Link>
        </div>
      </Form>
    </SignInCard>
  )
}
