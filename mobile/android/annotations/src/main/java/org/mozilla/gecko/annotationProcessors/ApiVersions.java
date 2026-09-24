/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

package org.mozilla.gecko.annotationProcessors;

import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import javax.xml.parsers.SAXParserFactory;
import org.xml.sax.Attributes;
import org.xml.sax.helpers.DefaultHandler;

final class ApiVersions {
  private static final class ApiClass {
    int since;
    final List<String> superNames = new ArrayList<>();
    final List<Integer> superSince = new ArrayList<>();
    final Map<String, Integer> methods = new HashMap<>();
    final Map<String, Integer> fields = new HashMap<>();
  }

  private final Map<String, ApiClass> mClasses = new HashMap<>();

  ApiVersions(File xml) throws Exception {
    SAXParserFactory.newInstance()
        .newSAXParser()
        .parse(
            xml,
            new DefaultHandler() {
              ApiClass mCurrent;

              private int since(Attributes a, int dflt) {
                final String s = a.getValue("since");
                return s == null ? dflt : Integer.parseInt(s.split("\\.")[0]);
              }

              @Override
              public void startElement(String uri, String local, String qName, Attributes a) {
                switch (qName) {
                  case "class":
                    mCurrent = new ApiClass();
                    mCurrent.since = since(a, 1);
                    mClasses.put(a.getValue("name"), mCurrent);
                    break;
                  case "extends":
                  case "implements":
                    mCurrent.superNames.add(a.getValue("name"));
                    mCurrent.superSince.add(since(a, mCurrent.since));
                    break;
                  case "method":
                    mCurrent.methods.put(a.getValue("name"), since(a, mCurrent.since));
                    break;
                  case "field":
                    mCurrent.fields.put(a.getValue("name"), since(a, mCurrent.since));
                    break;
                  default:
                    break;
                }
              }
            });
  }

  private int lookup(String owner, String key, boolean method) {
    final ApiClass cls = mClasses.get(owner);
    if (cls == null) {
      return -1;
    }
    final Integer own = (method ? cls.methods : cls.fields).get(key);
    if (own != null) {
      return own;
    }
    int best = -1;
    for (int i = 0; i < cls.superNames.size(); i++) {
      int v = lookup(cls.superNames.get(i), key, method);
      if (v != -1) {
        v = Math.max(v, cls.superSince.get(i));
        if (best == -1 || v < best) {
          best = v;
        }
      }
    }
    return best;
  }

  int getMethodVersion(String owner, String name, String desc) {
    return lookup(owner, name + desc, true);
  }

  int getFieldVersion(String owner, String name) {
    return lookup(owner, name, false);
  }
}
