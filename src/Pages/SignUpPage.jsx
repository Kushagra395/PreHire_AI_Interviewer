import React from 'react'
import { SignUp } from '@clerk/clerk-react';

const SignUpPage = () => {
  return (
    <div>
      <SignUp
        fallbackRedirectUrl="/interviews"
        signInUrl="/signin"
      />
    </div>
  )
}

export default SignUpPage
