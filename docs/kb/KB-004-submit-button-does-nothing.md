# KB-004 - "Clicking Submit on the travel form does nothing"

**Applies to:** MobilityTrack web page (`/ui`). **Related incident:** INC-004.

## Symptom
You fill in a travel record and click **Submit travel record**; no message appears and the record is
not saved. Other buttons (Get token, Show days) still work.

## Cause in plain language
A page update contained a typo that disconnected the Submit button from its action. The button was
displayed but not wired up. Fixed in CHG-004.

## Resolution
* Refresh the page (Ctrl+F5) to load the corrected version, then submit again.
* Workaround while it was broken: records could be submitted through the API / integration.

## Tier 1: resolve or route at first contact (browser DevTools)
1. Ask the user to press **F12**, open the **Console** tab and reload the page.
2. A red error like `TypeError: Cannot read properties of null (reading 'addEventListener')` means a
   front-end defect -> capture a screenshot of the console and route to Tier 1.5 as **P3**.
3. Check the **Network** tab while clicking Submit: no `POST /travel` request = front-end issue;
   a request with a red status = API issue (use the error code with KB-001/KB-002).
4. No console error and the page is old -> hard refresh (Ctrl+F5) usually resolves it.
