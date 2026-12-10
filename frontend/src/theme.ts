// PrimeVue Aura preset recoloured to the W7 wireframe: neutral greys, near-black primary, light only.
import { definePreset } from '@primeuix/themes'
import Aura from '@primeuix/themes/aura'

const SPINNER = '{neutral.500}'

export const AityPreset = definePreset(Aura, {
  components: {
    // one grey instead of Aura's four-colour spinner
    progressspinner: {
      colorScheme: {
        light: {
          root: { colorOne: SPINNER, colorTwo: SPINNER, colorThree: SPINNER, colorFour: SPINNER },
        },
      },
    },
  },
  semantic: {
    primary: {
      50: '{neutral.50}',
      100: '{neutral.100}',
      200: '{neutral.200}',
      300: '{neutral.300}',
      400: '{neutral.400}',
      500: '{neutral.500}',
      600: '{neutral.600}',
      700: '{neutral.700}',
      800: '{neutral.800}',
      900: '{neutral.900}',
      950: '{neutral.950}',
    },
    colorScheme: {
      light: {
        // neutral greys instead of Aura's slate, as in the wireframe
        surface: {
          0: '#ffffff',
          50: '{neutral.50}',
          100: '{neutral.100}',
          200: '{neutral.200}',
          300: '{neutral.300}',
          400: '{neutral.400}',
          500: '{neutral.500}',
          600: '{neutral.600}',
          700: '{neutral.700}',
          800: '{neutral.800}',
          900: '{neutral.900}',
          950: '{neutral.950}',
        },
        primary: {
          color: '#171717',
          contrastColor: '#ffffff',
          hoverColor: '#333333',
          activeColor: '#404040',
        },
        highlight: {
          background: '{neutral.100}',
          focusBackground: '{neutral.200}',
          color: '#171717',
          focusColor: '#171717',
        },
        formField: {
          borderColor: 'rgba(23, 23, 23, 0.28)',
          hoverBorderColor: 'rgba(23, 23, 23, 0.45)',
          focusBorderColor: '#171717',
        },
      },
    },
  },
})

/** PrimeVue options: styled mode with the preset; no dark mode in v1 (W7 decision 4). */
export const primeVueOptions = {
  theme: {
    preset: AityPreset,
    options: { darkModeSelector: false as const, cssLayer: false },
  },
}
