import React from 'react';
import { render, fireEvent } from '@testing-library/react-native';
import { Text } from 'react-native';
import { Button, Card, Badge, ErrorState, Loading } from '../src/components/ui';

describe('UI Components', () => {
  describe('Button', () => {
    test('renders title and responds to press', async () => {
      const onPress = jest.fn();
      const { getByText } = await render(<Button title="Submit" onPress={onPress} />);

      const button = getByText('Submit');
      expect(button).toBeTruthy();
      fireEvent.press(button);
      expect(onPress).toHaveBeenCalledTimes(1);
    });

    test('does not trigger onPress when disabled or loading', async () => {
      const onPress = jest.fn();
      const { getByRole } = await render(
        <Button title="Disabled" onPress={onPress} disabled />
      );

      fireEvent.press(getByRole('button'));
      expect(onPress).not.toHaveBeenCalled();
    });
  });

  describe('Card', () => {
    test('renders children inside card', async () => {
      const { getByText } = await render(
        <Card>
          <Text>Inside Card</Text>
        </Card>
      );
      expect(getByText('Inside Card')).toBeTruthy();
    });
  });

  describe('Badge', () => {
    test('renders label with variant styles', async () => {
      const { getByText } = await render(<Badge label="Encrypted" variant="success" />);
      expect(getByText('Encrypted')).toBeTruthy();
    });
  });

  describe('ErrorState', () => {
    test('renders error message and retry button', async () => {
      const onRetry = jest.fn();
      const { getByText } = await render(
        <ErrorState
          title="Network Failed"
          message="Could not reach PC"
          onRetry={onRetry}
        />
      );

      expect(getByText('Network Failed')).toBeTruthy();
      expect(getByText('Could not reach PC')).toBeTruthy();
      fireEvent.press(getByText('Try Again'));
      expect(onRetry).toHaveBeenCalledTimes(1);
    });
  });

  describe('Loading', () => {
    test('renders loading indicator and optional message', async () => {
      const { getByText } = await render(<Loading message="Pairing with server..." />);
      expect(getByText('Pairing with server...')).toBeTruthy();
    });
  });
});
