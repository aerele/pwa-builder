# PWA Builder

Build a Progressive Web App (PWA) from your Frappe DocTypes. Design screens with a drag-and-drop editor, preview the layout on a phone, and publish the result to GitHub as a separate Frappe app.

PWA Builder is an open-source project by [Aerele Technologies](https://github.com/aerele).

## Choose a branch

Match the Builder branch to the Frappe branch on your bench. Run `bench version` from the bench directory to check your installed Frappe version.

| Frappe | PWA Builder | Intended use |
| --- | --- | --- |
| v15 | [`version-15`](https://github.com/aerele/pwa-builder/tree/version-15) | Maintenance and stability fixes for v15 |
| v16 | [`version-16`](https://github.com/aerele/pwa-builder/tree/version-16) | Feature development and compatibility testing on v16 |
| develop | [`develop`](https://github.com/aerele/pwa-builder/tree/develop) | Work on upcoming Frappe changes |

The current CI workflow tests against Frappe v15. Test v16 and develop builds on a staging site before deploying them.

[PWA Build](https://github.com/aerele/pwa_build) provides the template for generated apps. Builder fetches it during publishing, so you only need to install PWA Builder. The template repository has matching version branches, but the current Builder fetches the template’s default branch.

## Install PWA Builder

Run these commands from your bench directory. Replace `site.example.com` with your site name and set `BRANCH` to the value from the table above.

```bash
SITE=site.example.com
BRANCH=version-15

bench get-app --branch "$BRANCH" pwa_builder https://github.com/aerele/pwa-builder.git
bench --site "$SITE" install-app pwa_builder
bench build --app pwa_builder
```

Open `https://site.example.com/pwa-builder` or select **PWA Builder** in Desk. A System Manager can assign the **PWA Builder User** role to people who need to design screens.

## Build your first app

1. **Create a project.** Choose **This Site** to use the current Frappe site, or **Another Site** to connect using a site URL and credentials.
2. **Add a screen.** Choose a DocType such as **ToDo**. Start with required fields, all available fields, or a blank canvas.
3. **Design the layout.** Drag fields onto the canvas, edit their properties in the inspector, and check the phone preview. Use undo and redo to refine the layout, then save.
4. **Arrange navigation.** Open **Flow** and drag screens into order. The first screen becomes the home screen.
5. **Validate the forms.** Have a System Manager configure the GitHub username and token in **Settings** first. Run validation and add any missing mandatory fields, including required child table columns.

## Publish and install the generated app

> **Use a dedicated GitHub repository for generated code.** Publishing can force-push to the target branch and overwrite manual changes. Keep custom work on a separate branch.

1. Ensure a Frappe worker is processing the `short` queue.
2. Open **Publish** and start the export. Follow the progress timeline until the repository link appears.
3. On the destination bench, fetch and install the generated app. Replace the example repository and site below with your own. The **Sales Mobile** project uses the app name `sales_mobile`.

```bash
SITE=site.example.com
bench get-app https://github.com/your-org/sales_mobile.git
bench --site "$SITE" install-app sales_mobile
bench --site "$SITE" migrate
```

Migration imports the generated screens. Open the route defined in the generated app’s `hooks.py`. Current builds use `/frontend`. Builds with the [project-specific route fix](https://github.com/aerele/pwa-builder/commit/2796ca88e324564cae5258623bcbc587c619e94e) use a path such as `/sales_mobile`.

## Development

The editor is a Vue 3 and frappe-ui application served at `/pwa-builder`. Start the Vite development server from the bench directory.

```bash
cd apps/pwa_builder/frontend
yarn install
yarn dev
```

Built assets are excluded from Git. After pulling frontend changes, run `bench build --app pwa_builder` from the bench directory.

Run the server tests on a dedicated test site with PWA Builder installed and tests enabled.

```bash
bench --site tests run-tests --app pwa_builder
```

When [reporting an issue](https://github.com/aerele/pwa-builder/issues), include your Frappe version, Builder branch, steps to reproduce, and expected and actual results. Remove credentials and tokens from logs and screenshots.

## License

[MIT](license.txt)
