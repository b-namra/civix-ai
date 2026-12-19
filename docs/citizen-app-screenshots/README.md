# Citizen app screenshots

Taken from the Expo **web** build in headless Chrome (430x900), in **demo mode**, so the report list holds sample data and nothing is sent anywhere. The GPS reading in 04/05/10 is Chrome's emulated position (27.7172, 85.324, ±12 m), not a real phone. These are not device screenshots: camera, secure storage and the offline queue under a real network drop have not been run on a phone or emulator.

| File | Shows |
| --- | --- |
| 02, 03 | My reports: received, under review, work started, marked fixed (with the after-photo note and the "is it fixed?" question), fix confirmed |
| 04, 05 | Report screen signed out: the sign-in prompt, GPS found, categories |
| 06, 07 | Account: sign in, create account (citizen only) |
| 08, 09, 10 | The same screens in Nepali |

Re-take them: start `npx expo start --web --port 8099` in `citizen-mobile` and run a CDP script like the one described in the PR.
